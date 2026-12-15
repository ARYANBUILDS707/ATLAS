"""Classical dark-region extraction from calibrated SAR backscatter (V3 p6, P1).

Input: a single-scene GeoTIFF of calibrated sigma0 (dB or linear power, as declared), with CRS and
affine transform. Legacy layout: band 1 is backscatter of undeclared polarization and band 2, if
used, is the water mask (1 water, 0 land). Declared layout (`Polarizations`): the caller names the
VV and VH band numbers, and the water mask is a separate band (`band_2` or `band_3`). Band
descriptions in the file, when they name a polarization, must agree. VH is never derived from VV.
Scene medians of VV and VH over water are recorded; a VH median not below VV is reported as a
warning (possible band swap), not refused: near the noise floor both bands can be equally dark.

Steps: validate, convert to dB, speckle median, local mean background over valid water, dark
contrast (background minus observed), threshold, opening and closing, 4-connected components,
polygonization and the existing slick geometry checks.

Every output is a *candidate* dark region for analyst review. Low wind, biogenic films and rain
cells also darken SAR images; this method cannot tell them from oil.
"""

import math
from typing import Literal

import numpy as np
import rasterio
import shapely
from pydantic import BaseModel, ConfigDict
from pyproj import CRS, Transformer
from rasterio.features import shapes
from rasterio.io import MemoryFile
from scipy import ndimage
from shapely.geometry import mapping, shape

from atlas_science.geometry import GeometryError, characterize, parse_geometry

METHOD_ID = "atlas-sar/dark-region-1"
# ATLAS measurement (D103, docs/evaluation/sar_nga_spill.md).
EVALUATION_SAMPLE = "NGA-Spill, 60 tiles, Niger Delta 2015-16"
EVALUATION_GAPS = "clean-scene and look-alike false alarms NOT EVALUATED"
CLASSICAL_EVALUATION_STATUS = (f"PARTIAL ({EVALUATION_SAMPLE}): oil IoU 0.38, precision 0.75, "
                               f"recall 0.43, Dice 0.55; {EVALUATION_GAPS}")
MAX_PIXELS = 16_000_000
_MAGIC = (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+")


class SarError(ValueError):
    """`reason` is a stable code."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(f"{reason}: {message}")
        self.reason, self.message = reason, message


class SarConfig(BaseModel):
    """Provisional engineering settings, fixed before any labelled evaluation."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    speckle_window_px: int = 3
    background_window_m: float = 5000.0
    contrast_db: float = 4.0
    opening_px: int = 1
    closing_px: int = 2
    min_area_m2: float = 250_000.0
    max_candidates: int = 20


Units = Literal["sigma0_db", "sigma0_linear"]
Water = Literal["band_2", "band_3", "all_water"]
_KNOWN = {"VV", "VH", "HH", "HV", "WATER", "WATER_MASK", "MASK"}


class Polarizations(BaseModel):
    """1-based band numbers of declared polarizations. Absent means not supplied."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    vv: int | None = None
    vh: int | None = None


class DetectorInfo(BaseModel):
    """Which detector produced a result. Classical results carry no model."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    kind: Literal["classical", "pretrained"] = "classical"
    method_id: str = "atlas-sar/dark-region-1"
    model: dict | None = None  # name, revision, sha256, licence, classes, limitations
    device: str | None = None
    tiles: int | None = None
    runtime_s: float | None = None
    peak_memory_mb: float | None = None
    evaluation_status: str = "NOT EVALUATED"
    experimental: bool = False
    inference: dict | None = None  # the settings actually used for this result


class Candidate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    rank: int
    geometry: dict
    area_m2: float
    pixels: int
    mean_contrast_db: float
    max_contrast_db: float
    touches_invalid_edge: bool
    mean_probability: float | None = None  # pretrained only: mean model oil probability


class Detection(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    method_id: str
    config: SarConfig
    units: Units
    water: Water
    crs: str
    width: int
    height: int
    pixel_area_m2: float
    valid_fraction: float
    candidates: tuple[Candidate, ...]
    rejected: tuple[str, ...]  # reasons for components that failed the geometry checks
    components_below_min_area: int
    polarizations: dict[str, int] | None = None  # declared band numbers; None: legacy band 1
    band_descriptions: tuple[str, ...] = ()
    median_db: dict[str, float] | None = None  # scene medians over valid water, per declared band
    warnings: tuple[str, ...] = ()
    detector: DetectorInfo = DetectorInfo()
    semantics: str = (
        "Candidate dark regions for analyst review, not confirmed oil. "
        "Accuracy: one independent 60-tile sample only (see detector evaluation status)."
    )


class Scene(BaseModel):
    model_config = ConfigDict(frozen=True)

    width: int
    height: int
    bands: int
    crs: str
    pixel_width_m: float
    pixel_height_m: float
    bounds_wgs84: tuple[float, float, float, float]


def _open(content: bytes):
    if content[:4] not in _MAGIC:
        raise SarError("unsupported_format", "a GeoTIFF file is required")
    try:
        memory = MemoryFile(content)
        dataset = memory.open()
    except rasterio.errors.RasterioError:
        raise SarError("unreadable", "not a readable GeoTIFF") from None
    if dataset.driver != "GTiff":
        raise SarError("unsupported_format", "a GeoTIFF file is required")
    return memory, dataset


def inspect(content: bytes) -> Scene:
    """Header checks only: cheap enough for intake."""
    memory, data = _open(content)
    with memory, data:
        if data.crs is None:
            raise SarError("missing_crs", "the raster has no coordinate reference system")
        t = data.transform
        if t.is_identity or t.b != 0 or t.d != 0 or t.a <= 0 or t.e >= 0:
            raise SarError("unsupported_transform", "a north-up affine transform is required")
        if data.width * data.height > MAX_PIXELS:
            raise SarError("too_large", f"at most {MAX_PIXELS} pixels")
        if data.count not in (1, 2, 3):
            raise SarError("unsupported_bands",
                           "expected one or two polarization bands and an optional water mask")
        crs = CRS.from_user_input(data.crs.to_wkt())
        left, bottom, right, top = data.bounds
        to_wgs84 = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
        bounds = to_wgs84.transform_bounds(left, bottom, right, top)
        if crs.is_projected:
            if crs.axis_info[0].unit_name not in ("metre", "meter"):
                raise SarError("unsupported_crs", "projected coordinates must be in metres")
            width_m, height_m = t.a, -t.e
        elif crs.is_geographic:
            latitude = math.radians((bounds[1] + bounds[3]) / 2)
            width_m, height_m = t.a * 111_320 * math.cos(latitude), -t.e * 110_574
        else:
            raise SarError("unsupported_crs", "a projected or geographic CRS is required")
        return Scene(
            width=data.width, height=data.height, bands=data.count, crs=crs.to_string(),
            pixel_width_m=width_m, pixel_height_m=height_m, bounds_wgs84=bounds,
        )


def _decibels(values: np.ndarray, valid: np.ndarray, units: Units) -> tuple[np.ndarray, np.ndarray]:
    """(dB, valid). Declared units are checked against what calibrated sigma0 can look like."""
    if not valid.any():
        raise SarError("no_valid_pixels", "the scene has no valid water pixel")
    sample = values[valid]
    if units == "sigma0_linear":
        if (sample < 0).mean() > 0.01 or np.median(sample) > 10:
            raise SarError("units_mismatch", "values do not look like linear sigma0 power")
        valid = valid & (values > 0)
        return 10 * np.log10(np.where(valid, values, 1.0)), valid
    if np.median(sample) >= 0 or sample.min() < -100:
        raise SarError("units_mismatch", "values do not look like sigma0 in dB")
    return values, valid


def _local_mean(values: np.ndarray, valid: np.ndarray, size: tuple[int, int]) -> np.ndarray:
    weight = ndimage.uniform_filter(valid.astype(np.float64), size, mode="constant")
    total = ndimage.uniform_filter(np.where(valid, values, 0.0), size, mode="constant")
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(weight > 0, total / weight, np.nan)


class Read(BaseModel):
    """Validated input, ready for a detector. Arrays are dB, invalid pixels already excluded."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    scene: Scene
    co_db: np.ndarray  # VV, or band 1 in the legacy layout
    cross_db: np.ndarray | None  # VH when declared
    valid: np.ndarray
    affine: object
    crs: object
    polarizations: dict[str, int] | None
    descriptions: tuple[str, ...]
    median_db: dict[str, float] | None = None
    warnings: tuple[str, ...] = ()
    validity: str = "intersection"
    valid_cross: np.ndarray | None = None  # VH validity when read per channel


# Validity handling (D126). "intersection" is the evaluated behaviour: one mask, VV and VH both
# valid. "per_channel": `valid` is VV validity (VV-only detectors), VH keeps its own mask in
# `valid_cross` and is NaN elsewhere; dual-channel users take valid & valid_cross.
Validity = Literal["intersection", "per_channel"]
VALIDITY_SUFFIX = "+vv-validity-1"


def _band(data, index: int, valid: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    raw = data.read(index, masked=True)
    values = np.asarray(raw.data, dtype=np.float64)
    return values, valid & ~np.ma.getmaskarray(raw) & np.isfinite(values)


def read(content: bytes, units: Units, water: Water,
         polarizations: Polarizations | None = None,
         validity: Validity = "intersection") -> Read:
    """Check band identities, water mask, units and no-data; return dB arrays."""
    scene = inspect(content)
    declared = None
    if polarizations is not None:
        declared = {k: v for k, v in polarizations.model_dump().items() if v is not None}
        if not declared:
            raise SarError("missing_polarization", "declare at least the VV band")
    water_band = {"band_2": 2, "band_3": 3, "all_water": None}[water]
    used = list((declared or {"legacy": 1}).values()) + ([water_band] if water_band else [])
    if len(set(used)) != len(used):
        raise SarError("band_conflict", "each band can have only one role")
    if water_band and water_band > scene.bands:
        raise SarError("missing_water_mask", f"band {water_band} with the water mask is required")
    if max(used) > scene.bands:
        raise SarError("missing_band", f"the raster has {scene.bands} band(s)")

    memory, data = _open(content)
    with memory, data:
        descriptions = tuple((d or "").strip() for d in data.descriptions)
        for role, index in (declared or {}).items():
            name = descriptions[index - 1].upper()
            if name in _KNOWN and name != role.upper():
                raise SarError("band_identity_mismatch",
                               f"band {index} is described as {name}, declared {role.upper()}")
        if water_band:
            name = descriptions[water_band - 1].upper()
            if name in _KNOWN - {"WATER", "WATER_MASK", "MASK"}:
                raise SarError("band_identity_mismatch",
                               f"band {water_band} is described as {name}, declared water mask")
        valid = np.ones((data.height, data.width), dtype=bool)
        co_index = declared.get("vv", 1) if declared else 1
        if declared and "vv" not in declared:
            raise SarError("missing_polarization", "the VV band is required")
        co, valid = _band(data, co_index, valid)
        cross, valid_cross = None, None
        if declared and "vh" in declared:
            if validity == "per_channel":
                cross, valid_cross = _band(data, declared["vh"], np.ones_like(valid))
            else:
                cross, valid = _band(data, declared["vh"], valid)
        if water_band:
            mask = data.read(water_band)
            if not np.isin(mask, (0, 1)).all():
                raise SarError("invalid_water_mask", "the water mask must contain only 0 and 1")
            valid &= mask == 1
        affine, crs = data.transform, CRS.from_user_input(data.crs.to_wkt())

    co_db, valid = _decibels(np.where(valid, co, 0.0), valid, units)
    cross_db = None
    if cross is not None and validity == "per_channel":
        valid_cross = valid_cross & valid
        if valid_cross.any():
            cross_db, valid_cross = _decibels(np.where(valid_cross, cross, 0.0), valid_cross, units)
            cross_db = np.where(valid_cross, cross_db, np.nan)
        else:
            cross_db = np.full(co_db.shape, np.nan)
    elif cross is not None:
        cross_db, valid = _decibels(np.where(valid, cross, 0.0), valid, units)
        if not valid.any():
            raise SarError("no_valid_pixels", "the scene has no valid water pixel")
    common = valid & valid_cross if valid_cross is not None else valid
    medians, warnings = None, ()
    if declared and valid.any():
        medians = {"vv": float(np.median(co_db[valid]))}
        if cross_db is not None and common.any():
            medians["vh"] = float(np.median(cross_db[common]))
            if medians["vh"] >= medians["vv"]:
                warnings = ("VH_NOT_DARKER_THAN_VV: the VH median is not below VV over water; "
                            "check the band order",)
    return Read(scene=scene, co_db=co_db, cross_db=cross_db, valid=valid, affine=affine,
                crs=crs, polarizations=declared, descriptions=descriptions, median_db=medians,
                validity=validity, valid_cross=valid_cross,
                warnings=warnings)


def contrast_db(scene: Scene, db: np.ndarray, valid: np.ndarray, config: SarConfig
                ) -> np.ndarray:
    """Local background minus speckle-filtered backscatter, over valid water."""
    # Fill invalid pixels before the speckle filter so land and no-data do not leak into water.
    fill = float(np.median(db[valid]))
    smooth = ndimage.median_filter(np.where(valid, db, fill), config.speckle_window_px)
    window = (
        max(3, round(config.background_window_m / scene.pixel_height_m)),
        max(3, round(config.background_window_m / scene.pixel_width_m)),
    )
    return np.where(valid, _local_mean(smooth, valid, window) - smooth, 0.0)


def candidates(data: Read, region_mask: np.ndarray, contrast: np.ndarray, config: SarConfig,
               probability: np.ndarray | None = None):
    """Components of a detection mask to checked candidate polygons, the same for every detector.

    Returns (candidates, rejected reasons, uint8 rank mask, components below the minimum area).
    """
    scene, valid = data.scene, data.valid
    cross = ndimage.generate_binary_structure(2, 1)
    labels, count = ndimage.label(region_mask & valid, cross)
    pixel_area = scene.pixel_width_m * scene.pixel_height_m
    sizes = np.bincount(labels.ravel(), minlength=count + 1)[1:]
    large = [i + 1 for i in np.argsort(-sizes, kind="stable") if sizes[i] * pixel_area
             >= config.min_area_m2]
    beside_invalid = ndimage.binary_dilation(~valid, cross)
    beside_invalid[[0, -1], :] = beside_invalid[:, [0, -1]] = True

    to_wgs84 = Transformer.from_crs(data.crs, "EPSG:4326", always_xy=True)
    found, rejected = [], []
    output = np.zeros(labels.shape, dtype=np.uint8)
    for label in large[: config.max_candidates]:
        region = labels == label
        outline = next(
            shape(g) for g, _ in shapes(region.astype(np.uint8), mask=region,
                                        transform=data.affine, connectivity=4)
        )
        polygon = shapely.transform(outline, to_wgs84.transform, interleaved=False)
        try:
            checked = parse_geometry(mapping(polygon))
            metrics = characterize(checked)
        except GeometryError as error:
            rejected.append(error.reason)
            continue
        rank = len(found) + 1
        output[region] = rank
        found.append(Candidate(
            rank=rank,
            geometry=mapping(checked),
            area_m2=metrics.area_m2,
            pixels=int(region.sum()),
            mean_contrast_db=float(contrast[region].mean()),
            max_contrast_db=float(contrast[region].max()),
            touches_invalid_edge=bool((region & beside_invalid).any()),
            mean_probability=None if probability is None else float(probability[region].mean()),
        ))
    return found, rejected, output, int(count - len(large))


def extract(content: bytes, units: Units, water: Water, config: SarConfig | None = None,
            polarizations: Polarizations | None = None, validity: Validity = "intersection"
            ) -> tuple[Detection, np.ndarray]:
    """Classical detector: (candidates, uint8 mask: candidate rank, 0 elsewhere). Deterministic.

    Uses one band: band 1 in the legacy layout, otherwise the declared VV band.
    """
    config = config or SarConfig()
    data = read(content, units, water, polarizations, validity)
    contrast = contrast_db(data.scene, data.co_db, data.valid, config)
    method_id = METHOD_ID if validity == "intersection" else METHOD_ID + VALIDITY_SUFFIX

    dark = data.valid & (contrast >= config.contrast_db)
    cross = ndimage.generate_binary_structure(2, 1)
    if config.opening_px:
        dark = ndimage.binary_opening(dark, cross, config.opening_px)
    if config.closing_px:
        padded = np.pad(dark, config.closing_px)
        closed = ndimage.binary_closing(padded, cross, config.closing_px)
        dark = closed[config.closing_px:-config.closing_px, config.closing_px:-config.closing_px]

    found, rejected, output, below = candidates(data, dark, contrast, config)
    detection = Detection(
        method_id=method_id, config=config, units=units, water=water, crs=data.scene.crs,
        width=data.scene.width, height=data.scene.height,
        pixel_area_m2=data.scene.pixel_width_m * data.scene.pixel_height_m,
        valid_fraction=float(data.valid.mean()), candidates=tuple(found),
        rejected=tuple(rejected), components_below_min_area=below,
        polarizations=data.polarizations, band_descriptions=data.descriptions,
        median_db=data.median_db, warnings=data.warnings,
        detector=DetectorInfo(method_id=method_id, evaluation_status=CLASSICAL_EVALUATION_STATUS,
                              inference=config.model_dump() | {"band": "VV" if
                                                              data.polarizations else "band 1"}
                              | ({"validity": validity} if validity != "intersection" else {})),
    )
    return detection, output


def annotation_coverage(content: bytes, geometry: dict,
                        polarizations: Polarizations | None) -> dict:
    """Does an analyst-drawn WGS84 polygon lie on valid pixels of this raster?

    Pixels whose centre is inside the polygon are counted; a pixel is valid if every declared
    polarization band (or band 1) has a finite, unmasked value. Passed means fully inside the
    raster footprint and every covered pixel valid. A check of the drawing, not of the slick.
    """
    from rasterio.features import geometry_mask

    try:
        polygon = shape(geometry)
    except Exception:
        raise SarError("invalid_geometry", "a GeoJSON Polygon or MultiPolygon is required") from None
    if polygon.geom_type not in ("Polygon", "MultiPolygon") or not polygon.is_valid:
        raise SarError("invalid_geometry", "a valid GeoJSON Polygon or MultiPolygon is required")
    scene = inspect(content)
    memory, data = _open(content)
    with memory, data:
        crs = CRS.from_user_input(data.crs.to_wkt())
        projected = shapely.transform(
            polygon, Transformer.from_crs("EPSG:4326", crs, always_xy=True).transform,
            interleaved=False)
        footprint = shapely.box(*data.bounds)
        inside = geometry_mask([mapping(projected)], (data.height, data.width), data.transform,
                               invert=True)
        valid = np.ones((data.height, data.width), dtype=bool)
        bands = [v for v in (polarizations.model_dump().values() if polarizations else ())
                 if v is not None] or [1]
        for index in bands:
            if index > scene.bands:
                raise SarError("missing_band", f"the raster has {scene.bands} band(s)")
            _, valid = _band(data, index, valid)
    pixels = int(inside.sum())
    good = int((inside & valid).sum())
    within = bool(footprint.contains(projected))
    return {"inside_raster": within, "pixels": pixels, "valid_pixels": good,
            "valid_fraction": good / pixels if pixels else 0.0,
            "passed": within and pixels > 0 and good == pixels, "bands": bands}


def mask_geotiff(source: bytes, mask: np.ndarray) -> bytes:
    """The candidate mask on the source grid."""
    memory, data = _open(source)
    with memory, data:
        crs, affine = data.crs, data.transform
    with MemoryFile() as output:
        with output.open(driver="GTiff", width=mask.shape[1], height=mask.shape[0], count=1,
                         dtype="uint8", crs=crs, transform=affine, compress="deflate") as written:
            written.write(mask, 1)
        return output.read()
