"""SAR raster intake and candidate detection (M4.2).

Two detectors, always named in the result: the classical dark-region extractor and the pinned
pretrained model (`atlas_science.sar_model`). Intake checks only the raster header. Detection runs in
the worker pool, never in a request. A finished result is a set of files under the case; its
presence is the success state. A failed pretrained run is reported as failed with its reason: it
never falls back to the classical detector. Candidates reach an investigation only through the
ordinary slick upload and analyst review.
"""

import hashlib
import importlib.util
import json
import uuid
import warnings
from functools import lru_cache
from pathlib import Path

import numpy as np
import rasterio
from atlas_science import sar_experimental, sar_physics, sar_suitability, sar_model
from atlas_science.sar import (
    METHOD_ID,
    Polarizations,
    SarConfig,
    SarError,
    annotation_coverage,
    extract,
    inspect,
    mask_geotiff,
)
from scipy import ndimage
from pyproj import Transformer
from rasterio.io import MemoryFile
from sqlalchemy.orm import Session

from atlas_api.config import Settings
from atlas_api.errors import NotFound, Rejected
from atlas_api.models import Asset, AssetKind, AuditEvent, Case
from atlas_api.repositories.slicks import SlickRepository
from atlas_api.schemas.detection import (
    DetectionCreate,
    DetectionResponse,
    DetectorStatus,
    SarAssetDetail,
)
from atlas_api.services.slicks import Provenance, check_data_mode
from atlas_api.storage import LocalArtifactStore, asset_key, validate_key

MEDIA_TYPE = "image/tiff"


def detection_key(case_id: uuid.UUID, detection_id: str, name: str) -> str:
    return validate_key(f"cases/{case_id}/detections/{detection_id}/{name}")


def intake(session: Session, store: LocalArtifactStore, case_id: uuid.UUID, raw: bytes,
           provenance: Provenance) -> SarAssetDetail:
    digest = hashlib.sha256(raw).hexdigest()
    if provenance.expected_sha256 not in (None, digest):
        raise Rejected(422, "validation_error", "content does not match the stated sha256",
                       "sha256")
    for name in ("provider", "product_id", "license"):
        if getattr(provenance, name) is None:
            raise Rejected(422, "validation_error", "is required for SAR rasters", name)
    try:
        scene = inspect(raw)
    except SarError as error:
        raise Rejected(422, "validation_error", str(error), "body") from None

    assets = SlickRepository(session)  # case lock and duplicate check are shared
    published = None
    try:
        with session.begin():
            case = assets.lock_case(case_id)
            if case is None:
                raise NotFound("case")
            check_data_mode(case, provenance.data_mode)
            if assets.has_asset(case_id, AssetKind.SAR, digest):
                raise Rejected(409, "conflict", "this file is already attached to the case")
            asset_id = uuid.uuid4()
            key = asset_key(case_id, asset_id, AssetKind.SAR)
            store.publish(key, raw)
            published = key
            asset = Asset(
                id=asset_id, case_id=case_id, kind=AssetKind.SAR,
                data_mode=provenance.data_mode, storage_key=key, sha256=digest,
                size_bytes=len(raw), media_type=MEDIA_TYPE, provider=provenance.provider,
                product_id=provenance.product_id, license=provenance.license,
                coverage=scene.model_dump(mode="json"), transforms=[],
            )
            session.add(asset)
            session.add(AuditEvent(case_id=case_id, event_type="sar_uploaded",
                                   details={"asset_id": str(asset_id), "sha256": digest}))
            session.flush()
            session.refresh(asset)
            response = SarAssetDetail(
                id=asset.id, case_id=case_id, kind=asset.kind, data_mode=asset.data_mode,
                sha256=digest, size_bytes=len(raw), media_type=MEDIA_TYPE,
                provider=asset.provider, product_id=asset.product_id, license=asset.license,
                coverage=scene, created_at=asset.created_at,
            )
    except BaseException:
        if published is not None:
            store.discard(published)
        raise
    return response


def prepare(session: Session, case_id: uuid.UUID, request: DetectionCreate) -> tuple[str, dict]:
    """(detection ID, request record) after checking the case and raster. Writes an audit event."""
    with session.begin():
        case = session.get(Case, case_id)
        if case is None:
            raise NotFound("case")
        asset = session.get(Asset, request.sar_asset_id)
        if asset is None or asset.case_id != case_id or asset.kind != AssetKind.SAR:
            raise NotFound("SAR asset")
        if request.acquired_at != case.observation_time:
            raise Rejected(422, "validation_error", "must equal the case observation time",
                           "acquired_at")
        _check_bands(request, asset.coverage.get("bands", 1))
        method = {"classical": METHOD_ID, "pretrained": sar_model.METHOD_ID,
                  "classical_x1": sar_experimental.ClassicalVariant().method_id,
                  "physics": sar_physics.PhysicsVariant().method_id}[request.detector]
        parts = [asset.sha256, request.units, request.water, method, SarConfig().model_dump()]
        if request.detector != "classical" or request.polarizations is not None:
            # Legacy classical requests keep their earlier identity.
            parts += [request.detector, (request.polarizations or Polarizations()).model_dump(),
                      sar_model.CARD.sha256 if request.detector == "pretrained" else None]
        identity = json.dumps(parts, sort_keys=True)
        detection_id = hashlib.sha256(identity.encode()).hexdigest()[:32]
        record = {
            "detection_id": detection_id, "sar_asset_id": str(asset.id),
            "sar_sha256": asset.sha256, "storage_key": asset.storage_key,
            "data_mode": asset.data_mode, "provider": asset.provider,
            "product_id": asset.product_id, "license": asset.license,
            "units": request.units, "water": request.water,
            "acquired_at": request.acquired_at.isoformat(),
            "detector": request.detector,
            "polarizations": (None if request.polarizations is None
                              else request.polarizations.model_dump()),
        }
        session.add(AuditEvent(case_id=case_id, event_type="sar_detection_requested",
                               details={"detection_id": detection_id, "asset_id": str(asset.id),
                                        "detector": request.detector, "method_id": method}))
    return detection_id, record


def _check_bands(request: DetectionCreate, bands: int) -> None:
    """Cheap request-time checks on band roles; pixel checks happen in the worker."""
    declared = request.polarizations
    if request.detector == "pretrained" and (declared is None or declared.vv is None
                                             or declared.vh is None):
        raise Rejected(422, "validation_error",
                       "the pretrained model needs declared VV and VH band numbers; VH is never "
                       "derived from VV", "polarizations")
    numbers = [n for n in (declared.model_dump().values() if declared else ()) if n is not None]
    if any(n < 1 or n > bands for n in numbers):
        raise Rejected(422, "validation_error", f"the raster has {bands} band(s)",
                       "polarizations")
    if declared is not None and declared.vv is None:
        raise Rejected(422, "validation_error", "the VV band is required", "polarizations")


def run_detection(settings: Settings, case_id: uuid.UUID, record: dict) -> dict | None:
    """Worker entry point. Returns an error description, or None after publishing the result."""
    store = LocalArtifactStore(settings.artifact_root)
    content = store.read(record["storage_key"])
    if hashlib.sha256(content).hexdigest() != record["sar_sha256"]:
        return {"code": "INPUT_INTEGRITY", "message": "the stored raster no longer matches"}
    declared = record.get("polarizations")
    polarizations = None if declared is None else Polarizations(**declared)
    classes = None
    try:
        if record.get("detector", "classical") == "pretrained":
            try:
                loaded = sar_model.load(settings.sar_model_path, settings.sar_model_threads)
                detection, mask, classes = sar_model.segment(
                    content, record["units"], record["water"], polarizations, loaded)
            except SarError:
                raise
            except Exception as error:  # report what failed; never fall back silently
                return {"code": "INFERENCE_FAILED",
                        "message": f"pretrained inference failed: {type(error).__name__}"}
        elif record.get("detector") == "classical_x1":
            detection, mask = sar_experimental.extract(
                content, record["units"], record["water"], polarizations,
                sar_experimental.ClassicalVariant())
        elif record.get("detector") == "physics":
            detection, mask = _physics(content, record["units"], record["water"])
        else:
            detection, mask = extract(content, record["units"], record["water"],
                                      polarizations=polarizations)
    except SarError as error:
        return {"code": error.reason.upper(), "message": error.message}

    document = {key: value for key, value in record.items() if key != "storage_key"}
    document["result"] = detection.model_dump(mode="json")
    files = {"mask.tif": mask_geotiff(content, mask)}
    if classes is not None:
        files["classes.tif"] = mask_geotiff(content, classes)
    overlay, bounds = _overlay(content, mask if classes is None else classes)
    files["overlay.png"] = overlay
    document["overlay_bounds"] = bounds
    document["file_sha256"] = {n: hashlib.sha256(d).hexdigest() for n, d in files.items()}
    files["result.json"] = json.dumps(document).encode()
    for name, data in files.items():  # result.json last: its presence means success
        key = detection_key(case_id, record["detection_id"], name)
        if not store.exists(key):
            store.publish(key, data)
    return None


def _physics(content: bytes, units, water):
    """physics-1 extraction, then quality and suitability diagnostics (D126). VV validity only.

    Reliability uses a band described NESZ_VV when the raster carries one; otherwise it is
    reported as not assessed. Tiers describe candidates; none is removed.
    """
    with MemoryFile(content) as memory, memory.open() as data:
        names = [(d or "").strip().upper() for d in data.descriptions]
        nesz = data.read(names.index("NESZ_VV") + 1).astype(np.float64) if "NESZ_VV" in names else None
    detection, mask, internals = sar_physics.extract(content, units, water, nesz_db=nesz)
    quality = sar_physics.assess_candidates(detection, mask, internals, nesz)
    read_ = internals["data"]
    suit = sar_suitability.assess(read_.co_db, read_.valid, internals["pixel_m"], nesz)
    info = detection.detector.model_copy(update={"inference": (detection.detector.inference or {}) | {
        "candidate_quality": quality,
        "observation_suitability": suit.model_dump(
            mode="json", exclude={"block_classes", "block_margin_db"}),
        "quality_semantics": ("Heuristic tiers and suitability classes, not probabilities. "
                              "Noise-floor pixels are never seed evidence.")}})
    return detection.model_copy(update={"detector": info}), mask


def _overlay(source: bytes, values: np.ndarray) -> tuple[bytes, list[list[float]]]:
    """RGBA PNG of detected pixels (1..254) and its lon/lat corners, for the dashboard map.

    The PNG keeps the raster grid; the map stretches it between the four corners, which is a
    display approximation, never used for measurement.
    """
    with MemoryFile(source) as memory, memory.open() as data:
        affine, crs, height, width = data.transform, data.crs, data.height, data.width
    hit = (values > 0) & (values < 255)
    rgba = np.zeros((4, height, width), dtype=np.uint8)
    rgba[0][hit], rgba[1][hit], rgba[2][hit], rgba[3][hit] = 230, 60, 40, 170
    with MemoryFile() as output, warnings.catch_warnings():
        # The PNG is deliberately not georeferenced: its corners are returned separately.
        warnings.simplefilter("ignore", rasterio.errors.NotGeoreferencedWarning)
        with output.open(driver="PNG", width=width, height=height, count=4,
                         dtype="uint8") as written:
            written.write(rgba)
        png = output.read()
    to_wgs84 = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    corners = [affine @ (0, 0), affine @ (width, 0), affine @ (width, height),
               affine @ (0, height)]
    return png, [list(to_wgs84.transform(x, y)) for x, y in corners]


@lru_cache(maxsize=4)
def _verified(path: str, size: int, mtime: float) -> bool:
    return sar_model.sha256_file(Path(path)) == sar_model.CARD.sha256


def statuses(settings: Settings) -> list[DetectorStatus]:
    """What each detector is, and whether the pretrained one can run here. No model is loaded."""
    card = sar_model.CARD
    path = settings.sar_model_path
    reason = None
    if not all(importlib.util.find_spec(m) for m in ("torch", "segmentation_models_pytorch")):
        reason = "torch or segmentation-models-pytorch is not installed"
    elif not path.is_file():
        reason = "the pinned model file is not installed (scripts/fetch_sar_model.py)"
    else:
        stat = path.stat()
        if stat.st_size != card.size_bytes or not _verified(str(path), stat.st_size,
                                                             stat.st_mtime):
            reason = "the installed model file does not match its pinned SHA-256"
    return [
        DetectorStatus(
            kind="classical", method_id=METHOD_ID, default=True, experimental=False,
            available=True,
            inputs="one calibrated sigma0 band (band 1, or the declared VV band)",
            classes=["dark region"], evaluation_status=_classical_evaluation(),
            limitations=["Finds regions darker than their surroundings; cannot tell oil from "
                         "low wind, biogenic films or rain cells."],
        ),
        DetectorStatus(
            kind="pretrained", method_id=sar_model.METHOD_ID, default=False, experimental=True,
            available=reason is None,
            reason=reason, inputs=card.inputs, classes=list(card.classes_output),
            evaluation_status=sar_model.EVALUATION_STATUS, limitations=list(card.limitations),
            model={"name": card.name, "repository": card.repository, "revision": card.revision,
                   "sha256": card.sha256, "licence": card.licence, "copyright": card.copyright,
                   "classes_declared": list(card.classes_declared),
                   "training_data": card.training_data},
            device="cpu",
        ),
        DetectorStatus(
            kind="classical_x1", method_id=sar_experimental.ClassicalVariant().method_id,
            default=False, experimental=True, available=True,
            inputs="one calibrated sigma0 band (band 1, or the declared VV band)",
            classes=["dark region"],
            evaluation_status=sar_experimental.CLASSICAL_X1_EVALUATION_STATUS,
            limitations=[
                "Experimental (D118): multi-scale local contrast with hysteresis; chosen on "
                "development tiles, measured once on held-out tiles.",
                "Finds more oil than the default on labelled tiles, with more false positives; "
                "on a real low-wind scene it marks large dark look-alike patches.",
                "Cannot tell oil from low wind, biogenic films or rain cells. Every candidate "
                "needs analyst review.",
            ],
        ),
        DetectorStatus(
            kind="physics", method_id=sar_physics.PhysicsVariant().method_id,
            default=False, experimental=True, available=True,
            inputs="noise-retained calibrated VV sigma0 (declared VV band); optional NESZ_VV band",
            classes=["dark region"],
            evaluation_status=sar_physics.EVALUATION_STATUS,
            limitations=[
                "Experimental (D126): robust local background and adaptive contrast on VV, with "
                "per-candidate quality tiers and observation suitability. Chosen on development "
                "data; all comparisons are retrospective, not fresh validation.",
                "Tiers and suitability are heuristic, not probabilities. Without a NESZ_VV band "
                "measurement reliability is not assessed.",
                "The effect of reliability tiers on genuine oil is unmeasured (no labelled oil "
                "with noise annotation). Every candidate needs analyst review.",
            ],
        ),
    ]


def _classical_evaluation() -> str:
    return sar_model.CLASSICAL_EVALUATION_STATUS


def stored(store: LocalArtifactStore, case_id: uuid.UUID, detection_id: str
           ) -> DetectionResponse | None:
    if len(detection_id) != 32 or not set(detection_id) <= set("0123456789abcdef"):
        raise NotFound("detection")
    key = detection_key(case_id, detection_id, "result.json")
    if not store.exists(key):
        return None
    document = json.loads(store.read(key))
    for name in ("units", "water", "mask_sha256", "file_sha256"):
        document.pop(name, None)
    return DetectionResponse(state="SUCCEEDED", **document)


# Display of a stored SAR raster for manual annotation. Display only: nothing here changes data
# or enters a score. The median option is a viewing aid, never applied to the stored raster.

DESPECKLE_PX = (0, 3, 5)


def _sar_asset(session: Session, case_id: uuid.UUID, asset_id: uuid.UUID) -> Asset:
    asset = session.get(Asset, asset_id)
    if asset is None or asset.case_id != case_id or asset.kind != AssetKind.SAR:
        raise NotFound("SAR asset")
    return asset


def _raster(store: LocalArtifactStore, asset: Asset) -> bytes:
    content = store.read(asset.storage_key)
    if hashlib.sha256(content).hexdigest() != asset.sha256:
        raise Rejected(409, "conflict", "the stored raster no longer matches its checksum")
    return content


def sar_display(session: Session, store: LocalArtifactStore, case_id: uuid.UUID,
                asset_id: uuid.UUID) -> dict:
    asset = _sar_asset(session, case_id, asset_id)
    with MemoryFile(_raster(store, asset)) as memory, memory.open() as data:
        bands = []
        for index in range(1, data.count + 1):
            raw = data.read(index, masked=True)
            values = np.asarray(raw.data, dtype=np.float64)
            finite = values[~np.ma.getmaskarray(raw) & np.isfinite(values)]
            low, high = (np.percentile(finite, (2, 98)) if finite.size else (None, None))
            bands.append({"index": index, "description": data.descriptions[index - 1] or "",
                          "p2": None if low is None else float(low),
                          "p98": None if high is None else float(high)})
        affine, crs, width, height = data.transform, data.crs, data.width, data.height
    to_wgs84 = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    corners = [list(to_wgs84.transform(*(affine @ corner))) for corner in
               ((0, 0), (width, 0), (width, height), (0, height))]
    return {"asset_id": str(asset.id), "sha256": asset.sha256, "product_id": asset.product_id,
            "provider": asset.provider, "license": asset.license, "data_mode": asset.data_mode,
            "width": width, "height": height, "crs": crs.to_string(), "corners": corners,
            "bands": bands, "despeckle_px": list(DESPECKLE_PX),
            "semantics": "display only: an 8-bit stretch of one band between its 2nd and 98th "
                         "percentiles; corners stretch the image approximately on the map"}


def sar_image(session: Session, store: LocalArtifactStore, case_id: uuid.UUID,
              asset_id: uuid.UUID, band: int, despeckle: int) -> bytes:
    if despeckle not in DESPECKLE_PX:
        raise Rejected(422, "validation_error", "must be 0, 3 or 5", "despeckle")
    asset = _sar_asset(session, case_id, asset_id)
    key = validate_key(f"cases/{case_id}/sar/{asset.id}/display_b{band}_m{despeckle}.png")
    if store.exists(key):
        return store.read(key)
    with MemoryFile(_raster(store, asset)) as memory, memory.open() as data:
        if not 1 <= band <= data.count:
            raise Rejected(422, "validation_error", f"the raster has {data.count} band(s)", "band")
        raw = data.read(band, masked=True)
    values = np.asarray(raw.data, dtype=np.float64)
    valid = ~np.ma.getmaskarray(raw) & np.isfinite(values)
    if not valid.any():
        raise Rejected(422, "validation_error", "the band has no valid pixel", "band")
    if despeckle:
        values = ndimage.median_filter(np.where(valid, values, np.median(values[valid])),
                                       despeckle)
    low, high = np.percentile(values[valid], (2, 98))
    grey = np.clip((values - low) / max(high - low, 1e-9) * 255, 0, 255).astype(np.uint8)
    with MemoryFile() as output, warnings.catch_warnings():
        warnings.simplefilter("ignore", rasterio.errors.NotGeoreferencedWarning)
        with output.open(driver="PNG", width=grey.shape[1], height=grey.shape[0], count=2,
                         dtype="uint8") as written:
            written.write(np.stack([grey, np.where(valid, 255, 0).astype(np.uint8)]))
        png = output.read()
    try:
        store.publish(key, png)
    except FileExistsError:  # a concurrent request rendered the same deterministic image first
        pass
    return png


def sar_coverage(session: Session, store: LocalArtifactStore, case_id: uuid.UUID,
                 asset_id: uuid.UUID, geometry: dict, polarizations: Polarizations | None
                 ) -> dict:
    asset = _sar_asset(session, case_id, asset_id)
    try:
        return annotation_coverage(_raster(store, asset), geometry, polarizations)
    except SarError as error:
        raise Rejected(422, "validation_error", str(error), "geometry") from None


def overlay(store: LocalArtifactStore, case_id: uuid.UUID, detection_id: str) -> bytes:
    if stored(store, case_id, detection_id) is None:
        raise NotFound("detection")
    key = detection_key(case_id, detection_id, "overlay.png")
    if not store.exists(key):  # results from before overlays existed
        raise NotFound("overlay")
    return store.read(key)
