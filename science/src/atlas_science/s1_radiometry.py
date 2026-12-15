"""Sentinel-1 IW GRD radiometry from annotation LUTs: `atlas-s1-grd/2` (D125). No network access.

Three methods on the same digital numbers (DN) of a radar-geometry window:

- ``with-noise`` (A): sigma0 = DN^2 / A^2. The thermal noise floor stays in.
- ``nr-nan`` (B): the original ATLAS adapter (`scripts/fetch_sentinel1_grd_window.py`), kept for
  comparison: range noise interpolated across the whole window (np.interp, clamped), multiplied by
  the azimuth block LUT (1 outside blocks); corrected power <= 0 becomes NaN, which merges
  noise-floor-limited observations with missing data.
- ``nr-snap-clip`` (C): SNAP-compatible thermal noise removal (senbox-org/microwave-toolbox
  Sentinel1RemoveThermalNoiseOp with S1NoiseLutBuilder.buildGRD and NoiseSubtraction, defaults):
  noise 0 outside the annotated azimuth blocks; within a block, the range vectors whose azimuth
  time falls in the block (else the nearest in time), interpolated linearly with end
  extrapolation, interpolated in azimuth time, times the block's azimuth LUT; negative corrected
  power is replaced by SNAP's default clip floor 1e-5 (DN^2 units) before calibration. The floor
  is SNAP's documented value, not an ATLAS choice, and every clipped pixel keeps its status flag.

Every method returns the same per-pixel status, so noise-floor-limited observations are never
mistaken for missing data or for reliable dark backscatter.
"""

from datetime import datetime
from xml.etree import ElementTree

import numpy as np
from scipy import ndimage

METHOD_ID = "atlas-s1-grd/2"
SNAP_CLIP_FLOOR_DN2 = 1e-5  # Sentinel1RemoveThermalNoiseOp.clipFloorValue default
Method = str  # "with-noise" | "nr-nan" | "nr-snap-clip"

# Status codes (uint8)
OUTSIDE_FOOTPRINT = 0  # DN == 0 connected to the window edge: no measurement acquired here
MISSING = 1  # DN == 0 enclosed inside the footprint: missing or corrupt measurement
RELIABLE = 2  # corrected power at least the noise power (SNR >= 0 dB)
LOW_SNR = 3  # 0 < corrected power < noise power (SNR < 0 dB)
NOISE_FLOOR = 4  # corrected power <= 0: indistinguishable from thermal noise
NOISE_UNKNOWN = 5  # DN > 0 outside every annotated noise block (no correction possible)
STATUS_NAMES = {OUTSIDE_FOOTPRINT: "outside_footprint", MISSING: "missing",
                RELIABLE: "reliable", LOW_SNR: "low_snr", NOISE_FLOOR: "noise_floor",
                NOISE_UNKNOWN: "noise_unknown"}


def _floats(text: str) -> np.ndarray:
    return np.array(text.split(), dtype=np.float64)


def _time(text: str) -> float:
    return datetime.fromisoformat(text).timestamp()


def calibration_vectors(xml: bytes):
    root = ElementTree.fromstring(xml)
    out = [(int(v.findtext("line")), _floats(v.findtext("pixel")), _floats(v.findtext("sigmaNought")))
           for v in root.iter("calibrationVector")]
    return np.array([o[0] for o in out]), [o[1] for o in out], [o[2] for o in out]


def range_noise_vectors(xml: bytes):
    """(lines, azimuth times in s, pixels, values)."""
    root = ElementTree.fromstring(xml)
    path, key = (("noiseRangeVector", "noiseRangeLut") if next(root.iter("noiseRangeVector"), None)
                 is not None else ("noiseVector", "noiseLut"))
    vs = list(root.iter(path))
    return (np.array([int(v.findtext("line")) for v in vs]),
            np.array([_time(v.findtext("azimuthTime")) for v in vs]),
            [_floats(v.findtext("pixel")) for v in vs], [_floats(v.findtext(key)) for v in vs])


def azimuth_noise_blocks(xml: bytes) -> list[dict]:
    root = ElementTree.fromstring(xml)
    return [{"swath": b.findtext("swath"),
             "first_line": int(b.findtext("firstAzimuthLine")),
             "last_line": int(b.findtext("lastAzimuthLine")),
             "first_sample": int(b.findtext("firstRangeSample")),
             "last_sample": int(b.findtext("lastRangeSample")),
             "lines": _floats(b.findtext("line")), "lut": _floats(b.findtext("noiseAzimuthLut"))}
            for b in root.iter("noiseAzimuthVector")]


def bilinear_grid(lines, pixels, values, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
    """Along pixel within each vector, then along line between vectors (np.interp, clamped)."""
    along = np.stack([np.interp(cols, p, v) for p, v in zip(pixels, values, strict=True)])
    out = np.empty((rows.size, cols.size))
    for j in range(cols.size):
        out[:, j] = np.interp(rows, lines, along[:, j])
    return out


def calibration_grid(xml: bytes, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
    return bilinear_grid(*calibration_vectors(xml), rows, cols)


def noise_grid_legacy(xml: bytes, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
    """The original ATLAS adapter's noise power (method B)."""
    lines, _, pixels, values = range_noise_vectors(xml)
    out = bilinear_grid(lines, pixels, values, rows, cols)
    az = np.ones_like(out)
    for b in azimuth_noise_blocks(xml):
        r = (rows >= b["first_line"]) & (rows <= b["last_line"])
        c = (cols >= b["first_sample"]) & (cols <= b["last_sample"])
        if r.any() and c.any():
            az[np.ix_(r, c)] = np.interp(rows[r], b["lines"], b["lut"])[:, None]
    return out * az


def _linear(x0, x1, y0, y1, x):
    return y0 + (x - x0) * (y1 - y0) / (x1 - x0)


def _segment_interp(xs: np.ndarray, ys: np.ndarray, at: np.ndarray) -> np.ndarray:
    """Piecewise linear with linear extrapolation beyond the ends (SNAP `interpol`)."""
    if xs.size < 2:
        return np.full(at.shape, ys[0], dtype=np.float64)
    i = np.clip(np.searchsorted(xs, at, side="left") - 1, 0, xs.size - 2)
    return _linear(xs[i], xs[i + 1], ys[i], ys[i + 1], at)


def noise_grid_snap(xml: bytes, rows: np.ndarray, cols: np.ndarray, first_line_time: float,
                    line_interval: float) -> tuple[np.ndarray, np.ndarray]:
    """SNAP-compatible GRD noise power (method C) and a mask of pixels inside a noise block."""
    _, times, pixels, values = range_noise_vectors(xml)
    out = np.zeros((rows.size, cols.size))
    covered = np.zeros_like(out, dtype=bool)
    for b in azimuth_noise_blocks(xml):
        r = (rows >= b["first_line"]) & (rows <= b["last_line"])
        c = (cols >= b["first_sample"]) & (cols <= b["last_sample"])
        if not (r.any() and c.any()):
            continue
        t0 = first_line_time + b["first_line"] * line_interval
        t1 = first_line_time + b["last_line"] * line_interval
        idx = np.flatnonzero((times >= t0) & (times <= t1))
        if idx.size == 0:
            idx = np.array([int(np.argmin(np.abs(times - 0.5 * (t0 + t1))))])
        cc = cols[c]
        ranges = np.stack([_segment_interp(pixels[k], values[k], cc) for k in idx])
        az = _segment_interp(b["lines"], b["lut"], rows[r])
        t = first_line_time + rows[r] * line_interval
        if idx.size == 1:
            grid = ranges[0][None, :] * np.ones((t.size, 1))
        else:
            vt = times[idx]
            k = np.clip(np.searchsorted(vt, t, side="left") - 1, 0, vt.size - 2)
            w = ((t - vt[k]) / (vt[k + 1] - vt[k]))[:, None]
            grid = ranges[k] + w * (ranges[k + 1] - ranges[k])
        out[np.ix_(r, c)] = grid * az[:, None]
        covered[np.ix_(r, c)] = True
    return out, covered


def footprint_status(dn: np.ndarray) -> np.ndarray:
    """OUTSIDE_FOOTPRINT for DN == 0 connected to the window edge, MISSING for enclosed zeros."""
    zero = dn == 0
    labels, _ = ndimage.label(zero)
    edge = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
    status = np.full(dn.shape, RELIABLE, dtype=np.uint8)
    status[zero] = MISSING
    status[np.isin(labels, edge[edge > 0])] = OUTSIDE_FOOTPRINT
    return status


def classify(dn: np.ndarray, noise: np.ndarray, covered: np.ndarray) -> np.ndarray:
    """Per-pixel measurement status from the SNAP-compatible noise power (DN^2 units)."""
    status = footprint_status(dn)
    measured = dn != 0
    corrected = dn.astype(np.float64) ** 2 - noise
    inside = measured & covered
    status[inside & (corrected >= noise) & (corrected > 0)] = RELIABLE
    status[inside & (corrected > 0) & (corrected < noise)] = LOW_SNR
    status[inside & (corrected <= 0)] = NOISE_FLOOR
    status[measured & ~covered] = NOISE_UNKNOWN
    return status


def sigma0(dn: np.ndarray, a_sigma: np.ndarray, noise: np.ndarray, method: Method,
           covered: np.ndarray | None = None) -> np.ndarray:
    """Linear sigma0. NaN where DN == 0 (no measurement) and, for method B only, where the original
    adapter wrote NaN. `noise` is in DN^2 units: the legacy grid for B, the SNAP grid for C."""
    dn2 = dn.astype(np.float64) ** 2
    corrected = dn2 - noise
    if method == "with-noise":
        power = dn2
    elif method == "nr-nan":
        power = np.where(corrected > 0, corrected, np.nan)
    elif method == "nr-snap-clip":
        inside = covered if covered is not None else np.ones(dn.shape, dtype=bool)
        power = np.where(inside, np.where(corrected > 0, corrected, SNAP_CLIP_FLOOR_DN2), dn2)
    else:
        raise ValueError(f"unknown method {method}")
    out = power / a_sigma ** 2
    out[dn == 0] = np.nan
    return out


def status_fractions(status: np.ndarray) -> dict:
    return {name: round(float((status == code).mean()), 6) for code, name in STATUS_NAMES.items()}


def validity_diagnostics(finite_vv: np.ndarray, finite_vh: np.ndarray, status_vv: np.ndarray,
                         status_vh: np.ndarray) -> dict:
    """Fractions of the output grid. `finite_*`: the band value is finite; `status_*`: warped
    status codes (255 outside the radar window). Invalid regions touching the raster edge are
    border invalid; enclosed ones are internal invalid (holes)."""
    footprint = (status_vv != 255) & (status_vv != OUTSIDE_FOOTPRINT)

    def split(invalid):
        labels, _ = ndimage.label(invalid)
        edge = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
        border = np.isin(labels, edge[edge > 0])
        return border, invalid & ~border

    out = {"footprint": float(footprint.mean())}
    for name, finite, status in (("vv", finite_vv, status_vv), ("vh", finite_vh, status_vh)):
        border, internal = split(~finite)
        out[f"{name}_valid"] = float(finite.mean())
        out[f"{name}_noise_floor"] = float((status == NOISE_FLOOR).mean())
        out[f"{name}_low_snr"] = float((status == LOW_SNR).mean())
        out[f"{name}_internal_invalid"] = float(internal.mean())
        out[f"{name}_border_invalid"] = float(border.mean())
    out["reliable_common_support"] = float(((status_vv == RELIABLE) & (status_vh == RELIABLE)
                                            & finite_vv & finite_vh).mean())
    out["vv_reliable"] = float(((status_vv == RELIABLE) & finite_vv).mean())
    return {k: round(v, 5) for k, v in out.items()}
