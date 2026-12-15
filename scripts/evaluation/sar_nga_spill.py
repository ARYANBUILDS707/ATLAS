"""Bounded evaluation of both SAR detectors on an independent labelled subset (M4.2, D103).

DATA: NGA-Spill, Sentinel-1 VV+VH patches with manual oil masks, Niger Delta 2015-2016
(Lateef et al., Zenodo 10.5281/zenodo.20111599, CC BY 4.0). REAL data. Not among the pretrained
model's documented training sources (Zenodo 8346860, 8253899, 13761290).

PROTOCOL, fixed before any result was seen:
- Population: every image with a matching mask in the archive listing.
- Sample: 60 images drawn uniformly without replacement, numpy default_rng(20261214), from the
  sorted list of image paths. Members are read from the 5 GB archive by HTTP range requests.
- Inputs, identical for both detectors: band 1 VV, band 2 VH, declared `sigma0_db` (the record does
  not state calibration; values fit sigma0 in dB), water `all_water` (no water mask is supplied, so
  land pixels, if any, count as water for both detectors).
- Outputs scored: each detector's final candidate mask (after the shared minimum-area and polygon
  steps). Secondary: the model's raw oil-class pixels before those steps.
- Truth: mask value 1 = oil. Pixel counts are summed over all sampled tiles (micro average).
- Metrics: oil IoU, precision, recall, Dice with their TP/FP/FN denominators; per-tile false-alarm
  rate on tiles whose mask has no oil (any detected pixel counts as a false alarm).
- Not measurable here: look-alike false positives (the dataset has no look-alike labels).
- Nothing is tuned: model, thresholds and SarConfig are the shipped defaults.

Run from backend/ (needs the ml extra and the installed model):
  uv run python ../scripts/evaluation/sar_nga_spill.py CACHE_DIR OUT_JSON
"""

import http.client
import io
import json
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
import rasterio

from atlas_science import sar_model
from atlas_science.sar import Polarizations, extract

URL = "https://zenodo.org/api/records/20111599/files/S1_Image_Mask.zip/content"
RECORD = "10.5281/zenodo.20111599"
SEED, SAMPLE = 20261214, 60
ROOT = Path(__file__).resolve().parents[2]
MODEL = ROOT / "models/tidetrace-oil-unet" / sar_model.CARD.revision / sar_model.CARD.file
BOTH = Polarizations(vv=1, vh=2)


class Remote(io.RawIOBase):
    """Seekable view of a remote file through HTTP range requests."""

    def __init__(self, url: str):
        self.url, self.pos, self.fetched = url, 0, 0
        head = urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=60)
        self.size = int(head.headers["Content-Length"])

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        self.pos = (offset if whence == 0 else self.pos + offset if whence == 1
                    else self.size + offset)
        return self.pos

    def readinto(self, buffer):
        if self.pos >= self.size:
            return 0
        end = min(self.size, self.pos + len(buffer)) - 1
        request = urllib.request.Request(self.url, headers={"Range": f"bytes={self.pos}-{end}"})
        for attempt in range(6):  # Zenodo answers 429/5xx under load
            try:
                data = urllib.request.urlopen(request, timeout=120).read()
                break
            except (urllib.error.URLError, http.client.HTTPException, OSError):
                if attempt == 5:
                    raise
                time.sleep(5 * 2**attempt)
        buffer[: len(data)] = data
        self.pos += len(data)
        self.fetched += len(data)
        return len(data)


def sample(names: set[str]) -> tuple[list[tuple[str, str]], int]:
    pairs = []
    for name in sorted(names):
        if "/images/" in name and name.endswith(".tif"):
            mask = name.replace("/images/", "/masks/")
            if mask in names:
                pairs.append((name, mask))
    chosen = np.random.default_rng(SEED).choice(len(pairs), size=SAMPLE, replace=False)
    return [pairs[i] for i in sorted(chosen)], len(pairs)


def counts(predicted: np.ndarray, truth: np.ndarray) -> dict[str, int]:
    return {"tp": int((predicted & truth).sum()), "fp": int((predicted & ~truth).sum()),
            "fn": int((~predicted & truth).sum()), "tn": int((~predicted & ~truth).sum())}


def metrics(total: dict[str, int]) -> dict[str, float | None]:
    tp, fp, fn = total["tp"], total["fp"], total["fn"]

    def ratio(a, b):
        return None if b == 0 else a / b

    return {"iou": ratio(tp, tp + fp + fn), "precision": ratio(tp, tp + fp),
            "recall": ratio(tp, tp + fn), "dice": ratio(2 * tp, 2 * tp + fp + fn)}


def main(cache: Path, out: Path) -> None:
    listing = cache / "archive_listing.json"  # the archive's member names, so reruns resume
    remote = None
    if not listing.is_file():
        remote = Remote(URL)
        cache.mkdir(parents=True, exist_ok=True)
        listing.write_text(json.dumps(sorted(zipfile.ZipFile(
            io.BufferedReader(remote, 1 << 20)).namelist())))
    pairs, population = sample(set(json.loads(listing.read_text())))
    fetched = 0

    def fetch(name: str, path: Path) -> None:
        nonlocal remote, fetched
        for attempt in range(5):
            try:
                remote = Remote(URL)  # a buffered reader closes its source when collected
                data = zipfile.ZipFile(io.BufferedReader(remote, 1 << 20)).read(name)
                fetched += remote.fetched
                remote = None
                break
            except (OSError, zipfile.BadZipFile, http.client.HTTPException):
                fetched += remote.fetched if remote else 0
                remote = None  # start again on a fresh connection
                if attempt == 4:
                    raise
                time.sleep(30 * (attempt + 1))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    loaded = sar_model.load(MODEL)
    detectors = ("classical", "pretrained", "pretrained_raw")
    totals = {d: {"tp": 0, "fp": 0, "fn": 0, "tn": 0} for d in detectors}
    alarms = {d: 0 for d in detectors}
    clean_tiles, tiles, rejected = 0, [], []
    for image_name, mask_name in pairs:
        image_path, mask_path = cache / image_name, cache / mask_name
        for name, path in ((image_name, image_path), (mask_name, mask_path)):
            if not path.is_file():
                fetch(name, path)
        with rasterio.open(image_path) as data:
            descriptions = data.descriptions
        content = image_path.read_bytes()
        with rasterio.open(mask_path) as data:
            truth = data.read(1) == 1
        row = {"image": image_name, "bands": list(descriptions), "oil_pixels": int(truth.sum()),
               "pixels": int(truth.size)}
        try:
            started = time.perf_counter()
            classical, classical_mask = extract(content, "sigma0_db", "all_water",
                                                polarizations=BOTH)
            row["classical_s"] = time.perf_counter() - started
            pretrained, model_mask, classes = sar_model.segment(content, "sigma0_db",
                                                                "all_water", BOTH, loaded)
        except Exception as error:  # an input the contract refuses is reported, not dropped
            rejected.append({"image": image_name, "reason": str(error)})
            continue
        row["pretrained_s"] = pretrained.detector.runtime_s
        predictions = {"classical": classical_mask > 0, "pretrained": model_mask > 0,
                       "pretrained_raw": classes == 1}
        clean = not truth.any()
        clean_tiles += clean
        for d, predicted in predictions.items():
            c = counts(predicted, truth)
            row[d] = c | {"candidates": None if d == "pretrained_raw" else
                          len((classical if d == "classical" else pretrained).candidates)}
            for k in c:
                totals[d][k] += c[k]
            if clean and predicted.any():
                alarms[d] += 1
        tiles.append(row)
        print(f"{len(tiles):3d} {image_name} oil={row['oil_pixels']} "
              f"classical={row['classical']['tp']}/{row['classical']['fp']} "
              f"model={row['pretrained']['tp']}/{row['pretrained']['fp']}", flush=True)

    result = {
        "dataset": {"name": "NGA-Spill", "record": RECORD, "licence": "CC BY 4.0",
                    "population_pairs": population, "seed": SEED, "sampled": SAMPLE,
                    "scored": len(tiles), "rejected": rejected,
                    "tiles_with_oil": len(tiles) - clean_tiles, "tiles_without_oil": clean_tiles,
                    "bytes_fetched_this_run": fetched + (remote.fetched if remote else 0)},
        "model": {"method_id": sar_model.METHOD_ID, "sha256": sar_model.CARD.sha256},
        "protocol": __doc__.split("PROTOCOL")[1].split("Run from")[0].strip(),
        "pixel_totals": totals,
        "metrics": {d: metrics(totals[d]) for d in detectors},
        "false_alarm_tiles": {d: {"alarms": alarms[d], "clean_tiles": clean_tiles}
                              for d in detectors},
        "runtime_s": {d: float(np.median([t[f"{d}_s"] for t in tiles]))
                      for d in ("classical", "pretrained")},
        "tiles": tiles,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps({k: result[k] for k in ("metrics", "false_alarm_tiles", "runtime_s")},
                     indent=1))
    print(json.dumps(result["dataset"] | {"rejected": len(rejected)}, indent=1))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
