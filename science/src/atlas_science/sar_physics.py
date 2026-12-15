"""Physics-aware dark-feature extraction, `atlas-sar/physics-1` (D126). EXPERIMENTAL.

Input: noise-retained VV sigma0 (dB) with VV-only validity; optionally the annotated NESZ (dB),
incidence angle and ERA5 wind. Candidate EXTRACTION and candidate QUALITY ASSESSMENT are separate.

Extraction (`extract`):
1. 3x3 mean in linear power (speckle reduction for detection only).
2. Robust local background: medians of blocks at two scales (`scales_m`), bilinearly upsampled,
   with the block median absolute deviation as the local spread.
3. Contrast = background - smoothed value (dB, max over scales); adaptive score = contrast / spread.
4. Weak elongated features: on a 20 m grid, the mean of the smoothed dB along lines of
   `line_m` in 8 orientations; line contrast = background - darkest oriented mean.
5. Seeds: contrast >= `seed_db` and score >= `seed_z`, or line contrast >= `line_db`; with NESZ,
   seeds must be RELIABLE pixels (SNR >= 0 dB): noise-floor pixels are never positive evidence.
   Hysteresis growth to contrast >= `grow_db` (growth may cross low-SNR pixels).
6. Shared ATLAS candidate steps (0.25 km2 minimum, polygons).

Quality (`assess_candidates`) reports per candidate: reliable fraction, noise-floor fraction,
contrast on reliable pixels, footprint-edge fraction (within 500 m of invalid VV), elongation,
texture ratio and wind context, and a heuristic tier (SUPPORTED / WEAK / UNSUPPORTED). The tier is
not a probability and does not remove candidates; callers choose which tiers to keep.
"""

import time

import numpy as np
from pydantic import BaseModel, ConfigDict
from scipy import ndimage

from atlas_science import sar_suitability as su
from atlas_science.sar import (
    Detection,
    DetectorInfo,
    Polarizations,
    SarConfig,
    Units,
    Water,
    candidates,
    read,
)
from atlas_science.sar_experimental import diagnostics, edge_distance

METHOD_FAMILY = "atlas-sar/physics-1"
STATUS = "EXPERIMENTAL: see docs/evaluation/sar_physics/ for measured results"
# Retrospective comparison on previously inspected data (D126); not fresh validation.
EVALUATION_STATUS = (
    "EXPERIMENTAL; RETROSPECTIVE (previously inspected data): Garcia test IoU 0.68 (all "
    "candidates; classical x1 0.68), NGA-Spill held-out IoU 0.63 (x1 0.55); GulfOilSAR test "
    "look-alike pixels marked oil 17.8% for all candidates, 9.9% without UNSUPPORTED (x1 47.1%); "
    "effect of reliability tiers on genuine oil NOT MEASURED")


class PhysicsVariant(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    scales_m: tuple[float, ...] = (1000.0, 3000.0)
    seed_db: float = 4.0  # selected on development data (selection.json)
    seed_z: float = 2.0
    grow_db: float = 1.5
    line_m: float = 1500.0
    line_db: float | None = None  # line filter available but off: it lowered the score
    edge_m: float = 500.0

    @property
    def method_id(self) -> str:
        return METHOD_FAMILY


def _block_stats(db, valid, size):
    h, w = db.shape
    hb, wb = -(-h // size), -(-w // size)
    p = np.pad(np.where(valid, db, np.nan), ((0, hb * size - h), (0, wb * size - w)),
               constant_values=np.nan)
    blocks = p.reshape(hb, size, wb, size).transpose(0, 2, 1, 3).reshape(hb, wb, -1)
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        med = np.nanmedian(blocks, -1)
        mad = np.nanmedian(np.abs(blocks - med[..., None]), -1) * 1.4826
    fill = np.nanmedian(med) if np.isfinite(med).any() else 0.0
    med = np.where(np.isfinite(med), med, fill)
    mad = np.where(np.isfinite(mad) & (mad > 0), mad, np.nanmedian(mad) if np.isfinite(mad).any() else 1.0)
    zoom = (hb * size / hb, wb * size / wb)
    up = ndimage.zoom(med, zoom, order=1, mode="nearest")[:h, :w]
    sp = ndimage.zoom(mad, zoom, order=1, mode="nearest")[:h, :w]
    return up, np.maximum(sp, 0.1)


def _line_kernels(length_px: int):
    kernels = []
    c = length_px // 2
    for k in range(8):
        a = np.pi * k / 8
        ker = np.zeros((length_px, length_px))
        for t in np.linspace(-c, c, 4 * length_px):
            ker[int(round(c + t * np.sin(a))), int(round(c + t * np.cos(a)))] = 1.0
        kernels.append(ker / ker.sum())
    return kernels


def _line_contrast(smooth_db, valid, background, pixel_m, line_m):
    f = max(1, int(round(20.0 / pixel_m)))
    h, w = smooth_db.shape
    hp, wp = -h % f, -w % f
    s = np.pad(np.where(valid, smooth_db, 0.0), ((0, hp), (0, wp)))
    v = np.pad(valid.astype(float), ((0, hp), (0, wp)))
    shape = (s.shape[0] // f, f, s.shape[1] // f, f)
    vs = v.reshape(shape).sum((1, 3))
    sd = np.where(vs > 0, s.reshape(shape).sum((1, 3)) / np.maximum(vs, 1), 0.0)
    vg = vs > 0
    length = max(5, int(round(line_m / (pixel_m * f))) | 1)
    darkest = np.full(sd.shape, np.inf)
    for ker in _line_kernels(length):
        num = ndimage.convolve(np.where(vg, sd, 0.0), ker, mode="constant")
        den = ndimage.convolve(vg.astype(float), ker, mode="constant")
        m = np.where(den > 0.8, num / np.maximum(den, 1e-6), np.inf)
        darkest = np.minimum(darkest, m)
    up = np.repeat(np.repeat(darkest, f, 0), f, 1)[:h, :w]
    return np.where(np.isfinite(up) & valid, background - up, 0.0)


def extract(content: bytes, units: Units, water: Water, variant: PhysicsVariant | None = None,
            nesz_db: np.ndarray | None = None, config: SarConfig | None = None
            ) -> tuple[Detection, np.ndarray, dict]:
    """(detection, uint8 candidate-rank mask, internals for quality assessment)."""
    variant, config = variant or PhysicsVariant(), config or SarConfig()
    started = time.perf_counter()
    data = read(content, units, water, Polarizations(vv=1), validity="per_channel")
    scene, valid = data.scene, data.valid
    pixel_m = float(np.sqrt(scene.pixel_width_m * scene.pixel_height_m))
    lin = np.where(valid, 10 ** (data.co_db / 10), 0.0)
    num = ndimage.uniform_filter(lin, 3, mode="constant")
    den = ndimage.uniform_filter(valid.astype(float), 3, mode="constant")
    smooth = np.where(valid & (den > 0), 10 * np.log10(np.maximum(num / np.maximum(den, 1e-9), 1e-12)),
                      0.0)
    contrast = np.full(smooth.shape, -np.inf)
    score = np.full(smooth.shape, -np.inf)
    background = None
    for s in variant.scales_m:
        bg, spread = _block_stats(smooth, valid, max(3, int(round(s / pixel_m))))
        background = bg if background is None else background
        c = bg - smooth
        contrast, score = np.maximum(contrast, c), np.maximum(score, c / spread)
    contrast = np.where(valid, contrast, 0.0)
    score = np.where(valid, score, 0.0)
    rel = su.reliable(data.co_db, valid, nesz_db)
    support = rel if rel is not None else valid
    seeds = support & (contrast >= variant.seed_db) & (score >= variant.seed_z)
    line = None
    if variant.line_db is not None:
        line = _line_contrast(smooth, valid, background, pixel_m, variant.line_m)
        seeds |= support & (line >= variant.line_db)
    grow = valid & ((contrast >= variant.grow_db) | (line >= variant.grow_db if line is not None
                                                     else False))
    cross = ndimage.generate_binary_structure(2, 1)
    labels, _ = ndimage.label(grow | seeds, cross)
    keep = np.unique(labels[seeds])
    dark = np.isin(labels, keep[keep > 0])
    if config.closing_px:
        p = config.closing_px
        dark = ndimage.binary_closing(np.pad(dark, p), cross, p)[p:-p, p:-p] & valid
    evidence = np.maximum(contrast, line) if line is not None else contrast
    found, rejected, mask, below = candidates(data, dark, evidence, config)
    detector = DetectorInfo(
        kind="classical", method_id=variant.method_id, evaluation_status=STATUS, experimental=True,
        runtime_s=round(time.perf_counter() - started, 3),
        inference=config.model_dump() | {"variant": variant.model_dump(), "band": "VV",
                                         "validity": "per_channel (VV)",
                                         "nesz": nesz_db is not None})
    detection = Detection(
        method_id=variant.method_id, config=config, units=units, water=water, crs=scene.crs,
        width=scene.width, height=scene.height,
        pixel_area_m2=scene.pixel_width_m * scene.pixel_height_m,
        valid_fraction=float(valid.mean()), candidates=tuple(found), rejected=tuple(rejected),
        components_below_min_area=below, polarizations=data.polarizations,
        band_descriptions=data.descriptions, median_db=data.median_db, warnings=data.warnings,
        detector=detector,
        semantics=("EXPERIMENTAL physics-aware dark features on noise-retained VV. Candidates for "
                   "analyst review, not confirmed oil; look-alikes are not classified."))
    return detection, mask, {"data": data, "smooth": smooth, "contrast": evidence,
                             "reliable": rel, "pixel_m": pixel_m}


def assess_candidates(detection: Detection, mask: np.ndarray, internals: dict,
                      nesz_db: np.ndarray | None = None, wind_ms: float | None = None,
                      edge_m: float = 500.0) -> list[dict]:
    """Per-candidate quality diagnostics and a heuristic tier (not a probability)."""
    data, rel, contrast = internals["data"], internals["reliable"], internals["contrast"]
    valid, pixel_m = data.valid, internals["pixel_m"]
    distance = edge_distance(valid) * pixel_m
    geo = {d["rank"]: d for d in diagnostics(data, mask, list(detection.candidates),
                                             edge_distance(valid), int(edge_m / pixel_m))}
    floor = None
    if nesz_db is not None:
        floor = valid & (10 ** (data.co_db / 10) <= 10 ** (nesz_db / 10))
    rows = []
    for c in detection.candidates:
        region = (mask == c.rank) & valid
        ring = ndimage.binary_dilation(region, iterations=10) & ~region & valid
        rel_frac = float(rel[region].mean()) if rel is not None else None
        rel_region = region & rel if rel is not None else region
        rel_contrast = float(contrast[rel_region].mean()) if rel_region.any() else None
        edge_frac = float((distance[region] <= edge_m).mean())
        inside = internals["smooth"][region]
        texture = (float(np.std(inside) / np.std(internals["smooth"][ring]))
                   if ring.sum() > 10 and np.std(internals["smooth"][ring]) > 0 else None)
        reasons = []
        if rel_frac is not None and rel_frac < 0.5:
            reasons.append("MOSTLY_NOISE_LIMITED")
        if edge_frac > 0.5:
            reasons.append("FOOTPRINT_EDGE")
        if rel_contrast is None or rel_contrast < 2.0:
            reasons.append("LOW_RELIABLE_CONTRAST")
        tier = ("UNSUPPORTED" if {"MOSTLY_NOISE_LIMITED", "FOOTPRINT_EDGE"} & set(reasons)
                else "WEAK" if reasons else "SUPPORTED")
        context = []
        if wind_ms is not None and wind_ms < su.LOW_WIND_MS:
            context.append("LOW_WIND_CONTEXT")
        if wind_ms is not None and wind_ms > su.HIGH_WIND_MS:
            context.append("HIGH_WIND_CONTEXT")
        rows.append({"rank": c.rank, "area_km2": round(c.area_m2 / 1e6, 3),
                     "reliable_fraction": None if rel_frac is None else round(rel_frac, 3),
                     "noise_floor_fraction": (None if floor is None
                                              else round(float(floor[region].mean()), 3)),
                     "reliable_contrast_db": None if rel_contrast is None else round(rel_contrast, 2),
                     "footprint_edge_fraction": round(edge_frac, 3),
                     "elongation": geo.get(c.rank, {}).get("elongation"),
                     "texture_ratio": None if texture is None else round(texture, 3),
                     "tier": tier, "reasons": reasons, "wind_context": context})
    return rows
