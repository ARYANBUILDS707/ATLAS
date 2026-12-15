"""Existing detectors on preprocessing variants A/B/C of one processed window (D125). No training.

  uv run python ../scripts/sar_preprocessing/run_detectors.py PROC_DIR OUT_JSON [LABELS_TIF]

VV-only detectors (classical, classical x1, v2) use VV validity only; TideTrace uses VV and VH.
Per run: candidates, flagged area, flagged area on noise-floor / low-SNR VV pixels, edge burden
(flagged fraction within 500 m of invalid data), internal no-data burden of the input, and mask
agreement (IoU) between variants. With LABELS_TIF (GulfOilSAR: 0 look-alike, 1 oil, 255 none),
look-alike pixels marked oil are scored on VV-valid pixels.
"""

import json
import sys
import time
from pathlib import Path

import numpy as np
import rasterio
from scipy import ndimage

from atlas_science import s1_radiometry as rad
from atlas_science import sar_experimental as x
from atlas_science import sar_model, sar_v2
from atlas_science.sar import Polarizations, extract, read

ROOT = Path(__file__).resolve().parents[2]
VV, BOTH = Polarizations(vv=1), Polarizations(vv=1, vh=2)
INPUTS = {"A": ("A_with-noise.tif", "sigma0_db"), "B": ("B_nr-nan.tif", "sigma0_db"),
          "C": ("C_nr-snap-clip_linear.tif", "sigma0_linear")}
PLAN = {"classical": "ABC", "classical_x1": "ABC", "tidetrace": "AC", "v2_unet_effb0": "ABC"}


def load_models():
    tide = sar_model.load(ROOT / "models/tidetrace-oil-unet" / sar_model.CARD.revision / "oil_unet_best.pt")
    pin = json.loads((ROOT / "docs/evaluation/sar_v2/train_unet_effb0.json").read_text())["checkpoint_sha256"]
    v2 = sar_v2.load(ROOT / "models/sar_v2/unet_effb0.pt", expected_sha256=pin)
    return tide, v2


def run(det, content, units, tide, v2):
    if det == "classical":
        return extract(content, units, "all_water", polarizations=VV)
    if det == "classical_x1":
        return x.extract(content, units, "all_water", VV, x.ClassicalVariant())
    if det == "tidetrace":
        return sar_model.segment(content, units, "all_water", BOTH, tide)[:2]
    return sar_v2.segment(content, units, "all_water", VV, v2)[:2]


def main(proc: Path, out: Path, labels: Path | None = None):
    tide, v2 = load_models()
    with rasterio.open(proc / "status.tif") as f:
        st_vv, st_vh = f.read(1), f.read(2)
    cls = None
    if labels is not None:
        with rasterio.open(labels) as f:
            cls = f.read(1)
    result = {"window": proc.name, "inputs": {}, "runs": {}, "agreement_iou": {}}
    masks = {}
    for key, (name, units) in INPUTS.items():
        content = (proc / name).read_bytes()
        vv_read = read(content, units, "all_water", VV)
        valid = vv_read.valid
        pixel_m = float(np.sqrt(vv_read.scene.pixel_width_m * vv_read.scene.pixel_height_m))
        labels_, _ = ndimage.label(~valid)
        edge = np.unique(np.concatenate([labels_[0], labels_[-1], labels_[:, 0], labels_[:, -1]]))
        internal = (labels_ > 0) & ~np.isin(labels_, edge)
        near = ndimage.distance_transform_edt(np.pad(valid, 1))[1:-1, 1:-1] * pixel_m <= 500
        px_km2 = vv_read.scene.pixel_width_m * vv_read.scene.pixel_height_m / 1e6
        result["inputs"][key] = {
            "file": name, "units": units, "vv_valid": round(float(valid.mean()), 5),
            "vv_internal_no_data": round(float(internal.mean()), 5),
            "vv_noise_floor_km2": round(float((st_vv == rad.NOISE_FLOOR).sum() * px_km2), 3),
            "validity": rad.validity_diagnostics(valid, np.isfinite(rasterio.open(proc / name).read(2)),
                                                 st_vv, st_vh)}
        for det, keys in PLAN.items():
            if key not in keys:
                continue
            started = time.perf_counter()
            d, mask = run(det, content, units, tide, v2)
            pred = mask > 0
            masks[(det, key)] = pred
            if cls is None:  # real scene: keep the mask (processed data) and candidates (docs)
                with rasterio.open(proc / name) as src:
                    prof = src.profile | {"count": 1, "dtype": "uint8", "nodata": 255,
                                          "compress": "deflate"}
                with rasterio.open(proc / f"mask_{det}_{key}.tif", "w", **prof) as dst:
                    dst.write(np.where(valid, pred, 255).astype(np.uint8), 1)
                feats = [{"type": "Feature", "geometry": c.geometry,
                          "properties": {"rank": c.rank, "area_km2": round(c.area_m2 / 1e6, 3),
                                         "mean_contrast_db": round(c.mean_contrast_db, 2),
                                         "noise_floor_fraction": round(float(
                                             (st_vv[mask == c.rank] == rad.NOISE_FLOOR).mean()), 3),
                                         "low_snr_fraction": round(float(
                                             (st_vv[mask == c.rank] == rad.LOW_SNR).mean()), 3),
                                         "detector": d.method_id, "input": key,
                                         "status": "UNREVIEWED CANDIDATE, not oil"}}
                         for c in d.candidates]
                gj = out.parent / f"real_{proc.name}" / f"{det}_{key}.geojson"
                gj.parent.mkdir(parents=True, exist_ok=True)
                gj.write_text(json.dumps({"type": "FeatureCollection", "features": feats},
                                         separators=(",", ":")))
            row = {"candidates": len(d.candidates), "seconds": round(time.perf_counter() - started, 2),
                   "flagged_km2": round(float(pred.sum() * px_km2), 3),
                   "flagged_on_vv_noise_floor_km2": round(float((pred & (st_vv == rad.NOISE_FLOOR)).sum() * px_km2), 3),
                   "flagged_on_vv_low_snr_km2": round(float((pred & (st_vv == rad.LOW_SNR)).sum() * px_km2), 3),
                   "edge_burden_within_500m_of_invalid": round(float((pred & near).sum() / max(1, pred.sum())), 4)}
            if cls is not None:
                la = (cls == 0) & valid
                row["lookalike_px"] = int(la.sum())
                row["lookalike_marked_oil_px"] = int((pred & la).sum())
                row["oil_px"] = int(((cls == 1) & valid).sum())
                row["oil_detected_px"] = int((pred & (cls == 1) & valid).sum())
            result["runs"][f"{det}|{key}"] = row
            print(det, key, row, flush=True)
    for det, keys in PLAN.items():
        for i, a in enumerate(keys):
            for b in keys[i + 1:]:
                m1, m2 = masks[(det, a)], masks[(det, b)]
                union = (m1 | m2).sum()
                result["agreement_iou"][f"{det}|{a}-{b}"] = (round(float((m1 & m2).sum() / union), 4)
                                                              if union else None)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=1) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]) if len(sys.argv) > 3 else None)
