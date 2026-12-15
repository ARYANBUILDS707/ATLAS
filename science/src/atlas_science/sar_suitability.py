"""SAR observation suitability for slick detection, `atlas-sar-suitability/1` (D126). EXPERIMENTAL.

A heuristic, physically motivated assessment, not a calibrated probability. It answers: where in
this scene could a dark slick be measured above the instrument noise?

Inputs: noise-retained VV sigma0 dB, its validity, and when available the annotated
noise-equivalent sigma0 (NESZ, dB; from `s1_radiometry`), incidence angle and ERA5 wind.

Per block (default 2 km):
- reliable fraction: valid pixels whose noise-corrected power is at least the noise power
  (SNR >= 0 dB, the RELIABLE status of `s1_radiometry`);
- background damping margin: 10 log10((B - N) / N) of the block's median linear background B and
  median NESZ N. It is the largest damping a slick could show while staying at the noise level.
  Oil typically damps C-band VV backscatter by about 3-10 dB (reported ranges; e.g. Alpers and
  Huehnerfuss 1989; Brekke and Solberg 2005). ATLAS uses MARGIN_SUITABLE_DB = 6 (a slick damped by
  up to 6 dB stays measurable) and MARGIN_LIMITED_DB = 3 as reference values, not universal
  thresholds; results are also reported with both shifted by +-1 dB.
- class: SUITABLE (margin >= 6 dB and >= half the pixels reliable), LIMITED (3-6 dB), or
  INSUFFICIENT (margin < 3 dB, or fewer than half the valid pixels reliable, or under half the
  block valid). Without NESZ the class is NOT_ASSESSED.

Wind is context only, never a gate: below about 3 m/s calm-water look-alikes are common and slicks
may lack contrast; above about 10-12 m/s slicks are often mixed into the sea. Low wind never
rejects a candidate.
"""

from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict

METHOD_ID = "atlas-sar-suitability/1"
MARGIN_SUITABLE_DB = 6.0
MARGIN_LIMITED_DB = 3.0
LOW_WIND_MS, HIGH_WIND_MS = 3.0, 10.0
Class = Literal["SUITABLE", "LIMITED", "INSUFFICIENT", "NOT_ASSESSED"]
CODES = {"NOT_ASSESSED": 0, "INSUFFICIENT": 1, "LIMITED": 2, "SUITABLE": 3}


class Suitability(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    method_id: str = METHOD_ID
    scene_class: Class
    block_m: float
    block_classes: np.ndarray  # uint8 CODES per block
    block_margin_db: np.ndarray  # float, NaN where not assessed
    fractions: dict  # share of assessed valid blocks per class
    sensitivity: dict  # fractions with both reference margins shifted by -1 and +1 dB
    reliable_fraction: float | None
    margin_db_percentiles: list[float] | None
    wind_ms: float | None
    wind_context: list[str]
    incidence_deg: list[float] | None
    statement: str

    def pixel_classes(self, shape: tuple[int, int], block_px: int) -> np.ndarray:
        up = np.repeat(np.repeat(self.block_classes, block_px, 0), block_px, 1)
        return up[:shape[0], :shape[1]]


def snr_db(vv_db: np.ndarray, nesz_db: np.ndarray) -> np.ndarray:
    """Noise-corrected SNR of noise-retained sigma0: 10 log10((S - N) / N); -inf at or below N."""
    s, n = 10 ** (vv_db / 10), 10 ** (nesz_db / 10)
    with np.errstate(divide="ignore", invalid="ignore"):
        return 10 * np.log10(np.where(s > n, (s - n) / n, 0.0))


def reliable(vv_db: np.ndarray, valid: np.ndarray, nesz_db: np.ndarray | None) -> np.ndarray | None:
    if nesz_db is None:
        return None
    return valid & np.isfinite(nesz_db) & (snr_db(vv_db, nesz_db) >= 0)


def _classify(margin, rel_frac, valid_frac, suitable_db, limited_db):
    out = np.zeros(margin.shape, dtype=np.uint8)
    assessed = np.isfinite(margin) & (valid_frac >= 0.5)
    out[assessed] = CODES["INSUFFICIENT"]
    ok = assessed & (rel_frac >= 0.5)
    out[ok & (margin >= limited_db)] = CODES["LIMITED"]
    out[ok & (margin >= suitable_db)] = CODES["SUITABLE"]
    return out, assessed


def _fractions(classes, assessed):
    n = max(1, int(assessed.sum()))
    return {k: round(float((classes[assessed] == v).sum() / n), 4)
            for k, v in CODES.items() if k != "NOT_ASSESSED"}


def assess(vv_db: np.ndarray, valid: np.ndarray, pixel_m: float, nesz_db: np.ndarray | None = None,
           incidence_deg: np.ndarray | None = None, wind_ms: float | None = None,
           block_m: float = 2000.0) -> Suitability:
    b = max(1, int(round(block_m / pixel_m)))
    h, w = vv_db.shape
    hb, wb = -(-h // b), -(-w // b)

    def blocks(a, fill):
        p = np.pad(a, ((0, hb * b - h), (0, wb * b - w)), constant_values=fill)
        return p.reshape(hb, b, wb, b).transpose(0, 2, 1, 3).reshape(hb, wb, b * b)

    v = blocks(valid, False)
    valid_frac = v.mean(-1)
    context = []
    if wind_ms is not None:
        if wind_ms < LOW_WIND_MS:
            context.append("LOW_WIND: calm-water look-alikes common; slick contrast may be weak")
        elif wind_ms > HIGH_WIND_MS:
            context.append("HIGH_WIND: slicks are often mixed into the sea and hard to see")
        else:
            context.append("MODERATE_WIND: within the range usually favourable for slick imaging")
    inc = ([round(float(np.nanpercentile(incidence_deg[valid], q)), 2) for q in (5, 50, 95)]
           if incidence_deg is not None and valid.any() else None)
    if nesz_db is None:
        classes = np.zeros((hb, wb), dtype=np.uint8)
        return Suitability(scene_class="NOT_ASSESSED", block_m=b * pixel_m, block_classes=classes,
                           block_margin_db=np.full((hb, wb), np.nan), fractions={},
                           sensitivity={}, reliable_fraction=None, margin_db_percentiles=None,
                           wind_ms=wind_ms, wind_context=context, incidence_deg=inc,
                           statement="No noise annotation: measurement reliability not assessed.")
    rel = reliable(vv_db, valid, nesz_db)
    lin = blocks(np.where(valid, 10 ** (vv_db / 10), np.nan), np.nan)
    noise = blocks(np.where(valid, 10 ** (nesz_db / 10), np.nan), np.nan)
    r = blocks(rel, False)
    with np.errstate(all="ignore"):
        import warnings

        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            bg, n = np.nanmedian(lin, -1), np.nanmedian(noise, -1)
        margin = 10 * np.log10(np.where(bg > n, (bg - n) / n, np.nan))
        margin = np.where(np.isfinite(bg) & np.isfinite(n) & ~(bg > n), -np.inf, margin)
        rel_frac = np.where(v.sum(-1) > 0, r.sum(-1) / np.maximum(1, v.sum(-1)), 0.0)
    classes, assessed = _classify(margin, rel_frac, valid_frac, MARGIN_SUITABLE_DB,
                                  MARGIN_LIMITED_DB)
    fr = _fractions(classes, assessed)
    sens = {}
    for shift in (-1.0, 1.0):
        c2, a2 = _classify(margin, rel_frac, valid_frac, MARGIN_SUITABLE_DB + shift,
                           MARGIN_LIMITED_DB + shift)
        sens[f"{shift:+g} dB"] = _fractions(c2, a2)
    if not assessed.any():
        scene = "INSUFFICIENT"
    elif fr["SUITABLE"] >= 0.5:
        scene = "SUITABLE"
    elif fr["INSUFFICIENT"] >= 0.5:
        scene = "INSUFFICIENT"
    else:
        scene = "LIMITED"
    finite = margin[assessed & np.isfinite(margin)]
    return Suitability(
        scene_class=scene, block_m=b * pixel_m, block_classes=classes,
        block_margin_db=np.where(assessed, margin, np.nan), fractions=fr, sensitivity=sens,
        reliable_fraction=round(float(rel.sum() / max(1, valid.sum())), 4),
        margin_db_percentiles=([round(float(np.percentile(finite, q)), 2) for q in (10, 50, 90)]
                               if finite.size else None),
        wind_ms=wind_ms, wind_context=context, incidence_deg=inc,
        statement=("Heuristic suitability from the background damping margin above the annotated "
                   "noise floor; not a probability of detection."))
