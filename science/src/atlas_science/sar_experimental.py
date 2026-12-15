"""Experimental SAR detector variants (final sprint, D118). Separately versioned; the evaluated
detectors in `sar` (atlas-sar/dark-region-1) and `sar_model` (TideTrace @1e69cb7) are unchanged.

Pretrained variant family `atlas-sar/tidetrace-x1` (same weights, same network):
- no-data-aware stitching: each tile's blending weight is scaled by the fraction of valid pixels
  in that tile, so mostly-empty tiles yield to better-supported overlapping tiles; tiles with no
  valid pixel are skipped;
- optional denser overlap (stride);
- optional fill of invalid pixels with the nearest valid value instead of the training mean
  (a PREPROCESSING CHANGE: inputs differ from what the model was trained on near no-data);
- optional scene offset (shift both bands so their valid-median mean equals the training mean)
  and range-trend removal (column-wise trend, an incidence-angle proxy for north-up S1 GRD):
  PREPROCESSING CHANGES;
- every candidate is FLAGGED with the fraction of its pixels within `border_px` of invalid
  support or the raster edge; optional suppression of mostly border-influenced candidates.

Classical variant family `atlas-sar/dark-region-x1`:
- conservative speckle reduction for detection (median or Lee), separate from display;
- multi-scale local contrast (max over background windows);
- optional hysteresis (seeds at the threshold, grown into a lower threshold);
- optional range-trend removal.

Both families report per-candidate quality diagnostics (border fraction, elongation, contrast,
flags). Flags never remove a candidate unless the variant's suppression option is on. Every output
remains a candidate for analyst review; look-alikes are not classified.
"""

from typing import Literal

import numpy as np
import shapely
from pydantic import BaseModel, ConfigDict
from scipy import ndimage

from atlas_science import sar_model
from atlas_science.sar import (
    Candidate,
    Detection,
    DetectorInfo,
    Polarizations,
    Read,
    VALIDITY_SUFFIX,
    SarConfig,
    Units,
    Water,
    _local_mean,
    candidates,
    contrast_db,
    read,
)

EXPERIMENTAL_STATUS = "EXPERIMENTAL: see docs/evaluation/sar_experimental/ for measured results"
# Measured once on the registered NGA-Spill held-out split after the development choice (D118).
CLASSICAL_X1_EVALUATION_STATUS = (
    "EXPERIMENTAL; PARTIAL (NGA-Spill held-out, 60 tiles, Niger Delta 2015-16): oil IoU 0.55, "
    "precision 0.85, recall 0.61, Dice 0.71 (original classical on the same tiles: 0.33, 0.94, "
    "0.34, 0.50); 4.6x more false-positive pixels; marks low-wind look-alike patches on a real "
    "scene; clean-scene and look-alike false alarms NOT EVALUATED")


class ModelVariant(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    stride_px: int = sar_model.TILE - sar_model.OVERLAP
    support_weighting: bool = True
    fill: Literal["training_mean", "nearest_valid"] = "training_mean"
    scene_offset: bool = False
    range_detrend: bool = False
    border_px: int = 32
    suppress_border_fraction: float | None = None  # drop candidates above this border fraction

    @property
    def method_id(self) -> str:
        return f"atlas-sar/tidetrace-x1@{sar_model.CARD.revision[:7]}"


class ClassicalVariant(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    speckle: Literal["median3", "median5", "lee7"] = "median5"
    scales_m: tuple[float, ...] = (1500.0, 5000.0, 15000.0)
    contrast_db: float = 4.0
    grow_db: float | None = 2.5  # hysteresis lower threshold; None: off
    range_detrend: bool = False
    border_px: int = 32
    suppress_border_fraction: float | None = None

    @property
    def method_id(self) -> str:
        return "atlas-sar/dark-region-x1"


def edge_distance(valid: np.ndarray) -> np.ndarray:
    """Pixel distance of each pixel to the nearest invalid pixel or the raster edge."""
    return ndimage.distance_transform_edt(np.pad(valid, 1))[1:-1, 1:-1]


def range_detrend(db: np.ndarray, valid: np.ndarray, width_px: int = 101) -> np.ndarray:
    """Remove a smooth column-wise (range) trend, keeping the scene median."""
    masked = np.where(valid, db, np.nan)
    with np.errstate(all="ignore"):
        import warnings

        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            profile = np.nanmedian(masked, axis=0)
    filled = np.isfinite(profile)
    if filled.sum() < 2:
        return db
    profile = np.interp(np.arange(profile.size), np.flatnonzero(filled), profile[filled])
    smooth = ndimage.uniform_filter1d(profile, min(width_px, profile.size), mode="nearest")
    return db - smooth[None, :] + float(np.median(db[valid]))


def _nearest_fill(values: np.ndarray, valid: np.ndarray) -> np.ndarray:
    if valid.all():
        return values
    index = ndimage.distance_transform_edt(~valid, return_distances=False, return_indices=True)
    return values[tuple(index)]


def model_inputs(data: Read, variant: ModelVariant, mean_db: float, std_db: float) -> np.ndarray:
    co, cross, valid = data.co_db, data.cross_db, data.valid
    if variant.range_detrend:
        co, cross = range_detrend(co, valid), range_detrend(cross, valid)
    if variant.scene_offset:
        shift = mean_db - 0.5 * (np.median(co[valid]) + np.median(cross[valid]))
        co, cross = co + shift, cross + shift
    if variant.fill == "nearest_valid":
        co, cross = _nearest_fill(co, valid), _nearest_fill(cross, valid)
        valid = np.ones_like(valid)
    return sar_model.prepare(co, cross, valid, mean_db, std_db)


def probabilities(x: np.ndarray, valid: np.ndarray, loaded: sar_model.Loaded,
                  variant: ModelVariant) -> tuple[np.ndarray, int]:
    import torch

    tile = sar_model.TILE
    _, h, w = x.shape
    pad = ((0, max(0, tile - h)), (0, max(0, tile - w)))
    if pad[0][1] or pad[1][1]:
        x = np.pad(x, ((0, 0), *pad), mode="reflect")
        valid = np.pad(valid, pad, mode="constant")
    _, height, width = x.shape
    total = np.zeros((3, height, width), dtype=np.float32)
    weight = np.zeros((height, width), dtype=np.float32)
    window = sar_model.taper()
    rows = sar_model.positions(height, tile, variant.stride_px)
    cols = sar_model.positions(width, tile, variant.stride_px)
    used = 0
    with torch.no_grad():
        for r in rows:
            for c in cols:
                support = float(valid[r:r + tile, c:c + tile].mean())
                if support == 0:
                    continue
                scale = support if variant.support_weighting else 1.0
                t = torch.from_numpy(np.ascontiguousarray(x[None, :, r:r + tile, c:c + tile]))
                p = torch.softmax(loaded.network(t), 1)[0].numpy()
                total[:, r:r + tile, c:c + tile] += p * window * scale
                weight[r:r + tile, c:c + tile] += window * scale
                used += 1
    out = total / np.maximum(weight, 1e-6)
    out[:, weight == 0] = np.array([1.0, 0.0, 0.0], dtype=np.float32)[:, None]
    return out[:, :h, :w], used


def diagnostics(data: Read, rank_mask: np.ndarray, found: list[Candidate], distance: np.ndarray,
                border_px: int) -> list[dict]:
    """Per-candidate quality measures. Flags describe; they do not classify oil."""
    near = distance <= border_px
    rows = []
    for c in found:
        region = rank_mask == c.rank
        ys, xs = np.nonzero(region)
        hull = shapely.MultiPoint(np.column_stack([xs, ys])).minimum_rotated_rectangle
        sides = sorted(
            float(np.hypot(*np.subtract(a, b)))
            for a, b in zip(hull.exterior.coords[:-1], hull.exterior.coords[1:], strict=True)
        )[::2] if hull.geom_type == "Polygon" else [1.0, 1.0]
        elongation = (max(sides) + 1) / (min(sides) + 1)
        border = float(near[region].mean())
        flags = []
        if border > 0.5:
            flags.append("BORDER_INFLUENCED")
        if c.touches_invalid_edge:
            flags.append("TOUCHES_INVALID_OR_EDGE")
        if c.mean_contrast_db < 1.0:
            flags.append("LOW_CONTRAST")
        rows.append({"rank": c.rank, "border_fraction": round(border, 4),
                     "elongation": round(elongation, 2),
                     "mean_contrast_db": round(c.mean_contrast_db, 3), "flags": flags})
    return rows


def _suppress(found, rank_mask, diag, limit):
    if limit is None:
        return found, rank_mask, diag, 0
    keep = [d["rank"] for d in diag if d["border_fraction"] <= limit]
    new_mask = np.zeros_like(rank_mask)
    kept, kept_diag = [], []
    for c, d in zip(found, diag, strict=True):
        if c.rank in keep:
            rank = len(kept) + 1
            new_mask[rank_mask == c.rank] = rank
            kept.append(c.model_copy(update={"rank": rank}))
            kept_diag.append(d | {"rank": rank})
    return kept, new_mask, kept_diag, len(found) - len(kept)


def _detection(data, method_id, config, units, water, found, rejected, below, detector, semantics):
    return Detection(
        method_id=method_id, config=config, units=units, water=water, crs=data.scene.crs,
        width=data.scene.width, height=data.scene.height,
        pixel_area_m2=data.scene.pixel_width_m * data.scene.pixel_height_m,
        valid_fraction=float(data.valid.mean()), candidates=tuple(found), rejected=tuple(rejected),
        components_below_min_area=below, polarizations=data.polarizations,
        band_descriptions=data.descriptions, median_db=data.median_db, warnings=data.warnings,
        detector=detector, semantics=semantics)


def segment(content: bytes, units: Units, water: Water, polarizations: Polarizations,
            loaded: sar_model.Loaded, variant: ModelVariant | None = None,
            config: SarConfig | None = None) -> tuple[Detection, np.ndarray, np.ndarray]:
    import time

    variant, config = variant or ModelVariant(), config or SarConfig()
    started = time.perf_counter()
    data = read(content, units, water, polarizations)
    sar_model.check_model_input(data)
    x = model_inputs(data, variant, loaded.mean_db, loaded.std_db)
    probs, tiles = probabilities(x, data.valid, loaded, variant)
    del x
    oil = (np.argmax(probs, axis=0) == sar_model.OIL) & data.valid
    contrast = contrast_db(data.scene, data.co_db, data.valid, config)
    found, rejected, mask, below = candidates(data, oil, contrast, config,
                                              probability=probs[sar_model.OIL])
    distance = edge_distance(data.valid)
    diag = diagnostics(data, mask, found, distance, variant.border_px)
    found, mask, diag, suppressed = _suppress(found, mask, diag, variant.suppress_border_fraction)
    classes = np.where(data.valid, oil.astype(np.uint8), 255).astype(np.uint8)
    detector = DetectorInfo(
        kind="pretrained", method_id=variant.method_id,
        model=sar_model.CARD.model_dump(mode="json") | {"method_id": variant.method_id},
        device=loaded.device, tiles=tiles, runtime_s=round(time.perf_counter() - started, 3),
        evaluation_status=EXPERIMENTAL_STATUS, experimental=True,
        inference=sar_model.inference_config(loaded) | {
            "variant": variant.model_dump(), "units": units, "water": water,
            "polarizations": data.polarizations, "candidate_diagnostics": diag,
            "suppressed_border_candidates": suppressed,
            "oil_pixels": int(oil.sum()),
            "oil_pixels_within_border": int((oil & (distance <= variant.border_px)).sum())},
    )
    semantics = ("EXPERIMENTAL variant of the pretrained model. Oil-class regions for analyst "
                 "review, not confirmed oil; look-alikes are not classified.")
    return (_detection(data, variant.method_id, config, units, water, found, rejected, below,
                       detector, semantics), mask, classes)


def _speckle(db: np.ndarray, valid: np.ndarray, kind: str) -> np.ndarray:
    fill = float(np.median(db[valid]))
    filled = np.where(valid, db, fill)
    if kind.startswith("median"):
        return ndimage.median_filter(filled, int(kind[-1]))
    size = 7  # Lee filter on linear power, back to dB
    power = 10 ** (filled / 10)
    mean = ndimage.uniform_filter(power, size)
    variance = np.maximum(ndimage.uniform_filter(power ** 2, size) - mean ** 2, 0)
    noise = float(np.median(variance / np.maximum(mean ** 2, 1e-12)))  # scene speckle level
    signal = np.maximum(variance - noise * mean ** 2, 0)
    gain = signal / np.maximum(variance, 1e-12)
    return 10 * np.log10(np.maximum(mean + gain * (power - mean), 1e-12))


def extract(content: bytes, units: Units, water: Water, polarizations: Polarizations | None = None,
            variant: ClassicalVariant | None = None, config: SarConfig | None = None,
            validity: str = "intersection") -> tuple[Detection, np.ndarray]:
    variant, config = variant or ClassicalVariant(), config or SarConfig()
    data = read(content, units, water, polarizations, validity)
    method_id = variant.method_id + ("" if validity == "intersection" else VALIDITY_SUFFIX)
    db = range_detrend(data.co_db, data.valid) if variant.range_detrend else data.co_db
    smooth = _speckle(db, data.valid, variant.speckle)
    scene = data.scene
    contrast = np.full(db.shape, -np.inf)
    for scale in variant.scales_m:
        window = (max(3, round(scale / scene.pixel_height_m)),
                  max(3, round(scale / scene.pixel_width_m)))
        contrast = np.maximum(contrast, _local_mean(smooth, data.valid, window) - smooth)
    contrast = np.where(data.valid & np.isfinite(contrast), contrast, 0.0)
    dark = data.valid & (contrast >= variant.contrast_db)
    cross = ndimage.generate_binary_structure(2, 1)
    if config.opening_px:
        dark = ndimage.binary_opening(dark, cross, config.opening_px)
    if variant.grow_db is not None:
        low = data.valid & (contrast >= variant.grow_db)
        labels, _ = ndimage.label(low, cross)
        seeds = np.unique(labels[dark & low])
        dark = np.isin(labels, seeds[seeds > 0])
    if config.closing_px:
        p = config.closing_px
        dark = ndimage.binary_closing(np.pad(dark, p), cross, p)[p:-p, p:-p]
    found, rejected, mask, below = candidates(data, dark, contrast, config)
    distance = edge_distance(data.valid)
    diag = diagnostics(data, mask, found, distance, variant.border_px)
    found, mask, diag, suppressed = _suppress(found, mask, diag, variant.suppress_border_fraction)
    detector = DetectorInfo(
        kind="classical", method_id=method_id,
        evaluation_status=(CLASSICAL_X1_EVALUATION_STATUS if variant == ClassicalVariant()
                           else EXPERIMENTAL_STATUS),
        experimental=True,
        inference=config.model_dump() | {"variant": variant.model_dump(), "band": "VV",
                                         "validity": validity,
                                         "candidate_diagnostics": diag,
                                         "suppressed_border_candidates": suppressed})
    semantics = ("EXPERIMENTAL multi-scale dark-region variant. Candidate dark regions for "
                 "analyst review, not confirmed oil; look-alikes are not classified.")
    return (_detection(data, method_id, config, units, water, found, rejected, below,
                       detector, semantics), mask)


__all__ = ["ClassicalVariant", "ModelVariant", "edge_distance", "extract", "range_detrend",
           "segment"]
