"""Score classical, classical x1 and the physics-aware detector on one dataset (D126).

  uv run python ../scripts/sar_physics/evaluate.py DATASET OUT_JSON [VARIANT_JSON]

DATASET: garcia_train | garcia_val | garcia_test | nga_heldout | gulf_val | gulf_test.
All detectors read VV with VV-only validity. Scored support (common to all detectors): VV-valid
labelled pixels. GulfOilSAR windows use the noise-retained raster (A) with NESZ; Garcia
(noise-removed, SNAP) and NGA-Spill (processing not stated) have no NESZ, so reliability and
suitability are NOT_ASSESSED there. Physics candidates are scored under three acceptances:
all, not_unsupported, supported_only. The physics detector abstains on a sample whose
suitability is INSUFFICIENT (reported with and without abstention).
"""

import json
import sys
import time
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image
from scipy import ndimage

from atlas_science import sar_experimental as x
from atlas_science import sar_physics as ph
from atlas_science import sar_suitability as su
from atlas_science.sar import Polarizations, extract

ROOT = Path(__file__).resolve().parents[2]
RAW, PROC = ROOT / "data/raw", ROOT / "data/processed/sar_preprocessing"
VV = Polarizations(vv=1)
MODES = ("all", "not_unsupported", "supported_only")


def samples(dataset):
    """(id, content, oil, labelled, lookalike, nesz, incidence)."""
    if dataset.startswith("garcia"):
        split = json.loads((ROOT / "docs/evaluation/sar_v2/splits.json").read_text())["garcia"]
        for t in split[dataset.split("_")[1]]["tiles"]:
            oil = np.asarray(Image.open(RAW / "garcia/IMAGES/LABELS-1D" / f"{t}_1D.png")) > 0
            yield (t, (RAW / "garcia/derived_nodata" / f"{t}.tif").read_bytes(), oil,
                   np.ones_like(oil), None, None, None)
    elif dataset == "nga_heldout":
        split = json.loads((ROOT / "docs/evaluation/sar_experimental/splits.json").read_text())
        for image, mask in split["heldout"]:
            with rasterio.open(RAW / "nga_spill" / mask) as f:
                oil = f.read(1) == 1
            yield image, (RAW / "nga_spill" / image).read_bytes(), oil, np.ones_like(oil), None, None, None
    else:
        sp = dataset.split("_")[1]
        for d in sorted((PROC / f"gulf_{sp}").glob("*/aux.tif")):
            w = d.parent
            with rasterio.open(RAW / "gulfoilsar/windows" / w.name / "labels.tif") as f:
                cls = f.read(1)
            with rasterio.open(w / "aux.tif") as f:
                aux = f.read()
            yield (w.name, (w / "A_with-noise.tif").read_bytes(), cls == 1, cls != 255, cls == 0,
                   aux[1], aux[0])


def finite_vv(content):
    with rasterio.MemoryFile(content) as m, m.open() as f:
        a = f.read(1)
    return np.isfinite(a)


def counts(pred, oil, support):
    return np.array([(pred & oil & support).sum(), (pred & ~oil & support).sum(),
                     (~pred & oil & support).sum()], dtype=np.int64)


def metrics(c):
    tp, fp, fn = c
    return {"iou": round(tp / max(1, tp + fp + fn), 4), "precision": round(tp / max(1, tp + fp), 4),
            "recall": round(tp / max(1, tp + fn), 4), "dice": round(2 * tp / max(1, 2 * tp + fp + fn), 4)}


def missed_oil_objects(pred, oil, support, pixel_area_m2):
    labels, n = ndimage.label(oil & support)
    if n == 0:
        return 0, 0
    sizes = ndimage.sum(np.ones_like(labels), labels, range(1, n + 1)) * pixel_area_m2
    hit = ndimage.maximum(pred.astype(int), labels, range(1, n + 1))
    big = sizes >= 0.25e6
    return int(big.sum()), int((big & (hit == 0)).sum())


def main(dataset, out, variant_json=None):
    variant = ph.PhysicsVariant(**json.loads(variant_json)) if variant_json else ph.PhysicsVariant()
    names = ["classical_vv", "classical_x1_vv"] + [f"physics|{m}" for m in MODES]
    tot = {n: np.zeros(3, dtype=np.int64) for n in names + [f"physics_abstain|{m}" for m in MODES]}
    la = {n: [0, 0] for n in tot}
    obj = {n: [0, 0] for n in tot}
    secs = {"classical_vv": [], "classical_x1_vv": [], "physics": []}
    tiers, abstained, samples_n, rel_cov, suit = {}, 0, 0, [], {}
    for sid, content, oil, labelled, look, nesz, inc in samples(dataset):
        support = labelled & finite_vv(content)
        samples_n += 1
        preds = {}
        t = time.perf_counter()
        d, m = extract(content, "sigma0_db", "all_water", polarizations=VV, validity="per_channel")
        secs["classical_vv"].append(time.perf_counter() - t)
        preds["classical_vv"] = m > 0
        t = time.perf_counter()
        d, m = x.extract(content, "sigma0_db", "all_water", VV, validity="per_channel")
        secs["classical_x1_vv"].append(time.perf_counter() - t)
        preds["classical_x1_vv"] = m > 0
        t = time.perf_counter()
        det, mask, inn = ph.extract(content, "sigma0_db", "all_water", variant, nesz)
        q = ph.assess_candidates(det, mask, inn, nesz)
        secs["physics"].append(time.perf_counter() - t)
        data = inn["data"]
        s = su.assess(data.co_db, data.valid, inn["pixel_m"], nesz, inc)
        suit[s.scene_class] = suit.get(s.scene_class, 0) + 1
        if inn["reliable"] is not None:
            rel_cov.append(float(inn["reliable"][support].mean()) if support.any() else 0.0)
        tier = {r["rank"]: r["tier"] for r in q}
        for r in q:
            tiers[r["tier"]] = tiers.get(r["tier"], 0) + 1
        allowed = {"all": {"SUPPORTED", "WEAK", "UNSUPPORTED"},
                   "not_unsupported": {"SUPPORTED", "WEAK"}, "supported_only": {"SUPPORTED"}}
        abstain = s.scene_class == "INSUFFICIENT"
        abstained += abstain
        for mode in MODES:
            keep = [k for k, v in tier.items() if v in allowed[mode]]
            p = np.isin(mask, keep) & (mask > 0)
            preds[f"physics|{mode}"] = p
            preds[f"physics_abstain|{mode}"] = p & (not abstain)
        for n, p in preds.items():
            tot[n] += counts(p, oil, support)
            if look is not None:
                la[n][0] += int((p & look & support).sum())
                la[n][1] += int((look & support).sum())
            a, b = missed_oil_objects(p, oil, support, det.pixel_area_m2)
            obj[n][0] += a
            obj[n][1] += b
        print(samples_n, sid, {n: int(p.sum()) for n, p in preds.items() if "abstain" not in n},
              s.scene_class, flush=True)
    total_cands = max(1, sum(tiers.values()))
    res = {
        "dataset": dataset, "samples": samples_n, "variant": variant.model_dump(),
        "scored_support": "VV-valid labelled pixels (common to all detectors)",
        "metrics": {n: metrics(c) for n, c in tot.items()},
        "pixel_counts_tp_fp_fn": {n: c.tolist() for n, c in tot.items()},
        "lookalike_fp_fraction": {n: round(v[0] / v[1], 4) if v[1] else None for n, v in la.items()},
        "lookalike_pixels": next(iter(la.values()))[1],
        "missed_oil_objects_ge_0_25km2": {n: f"{v[1]}/{v[0]}" for n, v in obj.items()},
        "physics_candidate_tiers": tiers,
        "physics_rejection_rate": {
            "not_unsupported": round(tiers.get("UNSUPPORTED", 0) / total_cands, 4),
            "supported_only": round(1 - tiers.get("SUPPORTED", 0) / total_cands, 4)},
        "suitability_classes": suit,
        "abstention_rate": round(abstained / max(1, samples_n), 4),
        "reliable_pixel_coverage_mean": round(float(np.mean(rel_cov)), 4) if rel_cov else None,
        "median_seconds": {k: round(float(np.median(v)), 3) for k, v in secs.items()},
    }
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps(res, indent=1) + "\n")
    print(json.dumps({k: res[k] for k in ("metrics", "lookalike_fp_fraction", "physics_candidate_tiers",
                                         "abstention_rate", "suitability_classes")}, indent=None))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
