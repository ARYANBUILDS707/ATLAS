"""Pretrained SAR oil segmentation: TideTrace U-Net++ (M4.2, D99-D103).

Third-party model, used for inference only, never retrained here:
  TideTrace oil slick segmenter, MIT licence, Copyright (c) 2026 TideTrace contributors.
  Weights: huggingface.co/N-1ACE/tidetrace-oil-unet, file `oil_unet_best.pt`, pinned below.
  Code that produced them: the `code/app/ml` snapshot in the same revision.
  Training data: Zenodo Sentinel-1 SAR oil spill dataset Parts I-III (10.5281/zenodo.8346860,
  .8253899, .13761290), CC BY 4.0, Trujillo-Acatitla et al.

Loading: the file's SHA-256 is checked, then `torch.load(weights_only=True)`; the network is built
locally with no encoder download and the state dict must match exactly. Remote code is never run.

Preprocessing, as in the weights' own code (`prepare_input`, `normalise_db`): sigma0 in dB, channels
[VH, VV, VH], invalid pixels set to the training mean, standardized with the checkpoint's mean and
standard deviation; 512-pixel tiles with 64-pixel overlap, cosine-tapered softmax stitching (floor
0.05), reflect padding below one tile; class = argmax. The upstream post-processing (closing) is
not used: ATLAS applies its own candidate steps to the oil class, the same as for the classical
detector.

Class semantics: the checkpoint declares sea, look-alike and mineral oil, but its training labels
contained no look-alike pixels (upstream report: `unsupervised_classes: [1]`). It is a binary oil
segmenter in practice; ATLAS reports look-alike pixel counts only as a diagnostic, never as a class.
"""

import hashlib
import os
import resource
import sys
import time
from pathlib import Path
import numpy as np
from pydantic import BaseModel, ConfigDict

from atlas_science.sar import (
    CLASSICAL_EVALUATION_STATUS,
    EVALUATION_GAPS,
    EVALUATION_SAMPLE,
    Candidate,
    Detection,
    DetectorInfo,
    Polarizations,
    Read,
    SarConfig,
    SarError,
    Units,
    Water,
    candidates,
    contrast_db,
    read,
)

class ModelCard(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    repository: str
    revision: str
    file: str
    sha256: str
    size_bytes: int
    licence: str
    copyright: str
    source_code: str
    architecture: str
    training_data: str
    inputs: str
    classes_declared: tuple[str, ...]
    classes_output: tuple[str, ...]
    limitations: tuple[str, ...]


CARD = ModelCard(
    name="TideTrace U-Net++ oil segmenter",
    repository="huggingface.co/N-1ACE/tidetrace-oil-unet",
    revision="1e69cb749a0ad8e453f6c756f7c806bbc61216d9",
    file="oil_unet_best.pt",
    sha256="3cd5d7fdf973df7c547a5032bb02d625e40d93a6f7a77c4e0c536c288f3a112f",
    size_bytes=26_644_371,
    licence="MIT",
    copyright="Copyright (c) 2026 TideTrace contributors",
    source_code="github.com/S-T-A-RNalin1/tidetrace (MIT)",
    architecture="UnetPlusPlus, timm-efficientnet-b0 encoder, 3 output channels",
    training_data=(
        "Zenodo Sentinel-1 SAR oil spill dataset Parts I-III (10.5281/zenodo.8346860, "
        ".8253899, .13761290), CC BY 4.0; exact tile list not published"
    ),
    inputs="Sentinel-1 sigma0 in dB, VV and VH; about 10 m pixels",
    classes_declared=("sea", "look_alike", "mineral_oil"),
    classes_output=("not_oil", "oil"),
    limitations=(
        "Experimental. Classical detection is the default; this model is not shown to "
        "outperform it.",
        "Does not implement verified look-alike classification: the look-alike class was never "
        "trained (no look-alike labels), so it is binary oil / not oil in practice.",
        "Cannot tell oil from low wind, biogenic films or rain cells by class; output is a "
        "candidate for analyst review, not confirmed oil.",
        "Needs VV and VH; single-polarization scenes are refused, VH is never derived.",
        "Trained on sigma0 of unstated thermal-noise handling; scenes far from the training "
        "level (mean -20.9 dB) are outside its experience.",
        "Author-reported metrics were measured on tiles from its own training archive and are "
        "not ATLAS measurements.",
        "Measured by ATLAS on one independent sample: high precision, low recall (finds about "
        "a quarter of labelled oil pixels); see evaluation status.",
        "That evaluation is partial: the sample's calibration is not stated by its publisher, "
        "overlap with the model's training images is unverified, and false alarms on clean "
        "scenes and look-alikes were not measured.",
        "Fills no-data with its training mean: sea near large no-data areas or in mostly-empty "
        "tiles is often marked oil (on one real scene, 52% within 500 m of no-data against 7% "
        "beyond 5 km).",
        "Every candidate needs analyst review before it can enter an investigation.",
    ),
)
METHOD_ID = f"atlas-sar/tidetrace-oil-unet@{CARD.revision[:7]}"
EXPECTED_META = {"arch": "UnetPlusPlus", "encoder": "timm-efficientnet-b0", "classes": 3,
                 "in_channels": 3, "tile": 512}
TILE, OVERLAP, TAPER_FLOOR, OIL, LOOK_ALIKE = 512, 64, 0.05, 2, 1
MAX_PIXELS = 16_000_000
MIN_SIDE_PX = 64
PIXEL_RANGE_M = (5.0, 15.0)

# ATLAS measurements (D103, docs/evaluation/sar_nga_spill.md): one independent 60-tile sample from
# one region. Clean-scene and look-alike false alarms could not be measured.
EVALUATION_STATUS = (f"PARTIAL ({EVALUATION_SAMPLE}): oil IoU 0.23, precision 1.00, "
                     f"recall 0.23, Dice 0.38; {EVALUATION_GAPS}")


class Loaded(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    network: object
    device: str
    mean_db: float
    std_db: float
    load_s: float
    threads: int = 4


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def load(path: Path, threads: int = 4) -> Loaded:
    """Verify and load the pinned checkpoint on the CPU. Raises SarError with a stable reason.

    MPS is not used: on real Sentinel-1 input its probabilities differed from CPU by up to 0.009
    and changed the class of some pixels (D102), so results would depend on the device.
    """
    started = time.perf_counter()
    path = Path(path)
    if not path.is_file():
        raise SarError("model_missing", "the pinned model file is not installed")
    if path.stat().st_size != CARD.size_bytes or sha256_file(path) != CARD.sha256:
        raise SarError("model_integrity", "the model file does not match its pinned SHA-256")
    try:
        os.environ.setdefault("HF_HUB_OFFLINE", "1")  # never fetch anything while loading
        import segmentation_models_pytorch as smp
        import torch
    except ImportError:
        raise SarError("model_dependencies", "torch or segmentation-models-pytorch missing"
                       ) from None
    try:
        blob = torch.load(path, map_location="cpu", weights_only=True)
    except Exception as error:  # restricted unpickler refused, or corrupt
        raise SarError("unsafe_checkpoint", f"restricted loading failed: {type(error).__name__}"
                       ) from None
    meta = blob.get("meta", {}) if isinstance(blob, dict) else {}
    if any(meta.get(k) != v for k, v in EXPECTED_META.items()) or "state_dict" not in blob:
        raise SarError("unexpected_checkpoint", "checkpoint metadata differs from the pin")
    norm = meta.get("normalisation", {})
    mean, std = float(norm.get("mean_db", np.nan)), float(norm.get("std_db", np.nan))
    if not (np.isfinite(mean) and np.isfinite(std) and std > 1e-3):
        raise SarError("unexpected_checkpoint", "checkpoint normalization is unusable")

    torch.set_num_threads(max(1, threads))
    network = smp.UnetPlusPlus(encoder_name=meta["encoder"], encoder_weights=None,
                               in_channels=meta["in_channels"], classes=meta["classes"])
    network.load_state_dict(blob["state_dict"], strict=True)
    network.eval()
    return Loaded(network=network, device="cpu", mean_db=mean, std_db=std,
                  load_s=time.perf_counter() - started, threads=max(1, threads))


def prepare(co_db: np.ndarray, cross_db: np.ndarray, valid: np.ndarray, mean_db: float,
            std_db: float) -> np.ndarray:
    """(3, h, w) float32: [VH, VV, VH], invalid set to the training mean, then standardized."""
    cross = np.where(valid, cross_db, mean_db)
    co = np.where(valid, co_db, mean_db)
    return ((np.stack([cross, co, cross]) - mean_db) / std_db).astype(np.float32)


def taper(size: int = TILE, overlap: int = OVERLAP) -> np.ndarray:
    weight = np.ones(size, dtype=np.float32)
    ramp = 0.5 * (1.0 - np.cos(np.linspace(0.0, np.pi, overlap, dtype=np.float32)))
    ramp = np.maximum(ramp, TAPER_FLOOR)
    weight[:overlap], weight[-overlap:] = ramp, ramp[::-1]
    return np.outer(weight, weight)


def positions(length: int, tile: int = TILE, stride: int = TILE - OVERLAP) -> list[int]:
    if length <= tile:
        return [0]
    found = list(range(0, length - tile + 1, stride))
    if found[-1] != length - tile:
        found.append(length - tile)
    return found


def probabilities(x: np.ndarray, loaded: Loaded) -> tuple[np.ndarray, int]:
    """Stitched softmax (3, h, w) of a prepared array, one tile at a time."""
    import torch

    _, h, w = x.shape
    if h < TILE or w < TILE:
        x = np.pad(x, ((0, 0), (0, max(0, TILE - h)), (0, max(0, TILE - w))), mode="reflect")
    _, height, width = x.shape
    total = np.zeros((3, height, width), dtype=np.float32)
    weight = np.zeros((height, width), dtype=np.float32)
    window = taper()
    rows, cols = positions(height), positions(width)
    with torch.no_grad():
        for r in rows:
            for c in cols:
                tile = torch.from_numpy(np.ascontiguousarray(x[None, :, r:r + TILE, c:c + TILE]))
                p = torch.softmax(loaded.network(tile), 1)[0].numpy()
                total[:, r:r + TILE, c:c + TILE] += p * window
                weight[r:r + TILE, c:c + TILE] += window
    return (total / np.maximum(weight, 1e-6))[:, :h, :w], len(rows) * len(cols)


def check_model_input(data: Read) -> None:
    """Model-specific requirements, beyond the general SAR contract."""
    scene = data.scene
    if data.cross_db is None:
        raise SarError("missing_polarization",
                       "the pretrained model needs declared VV and VH bands; VH is never derived")
    if scene.width * scene.height > MAX_PIXELS:
        raise SarError("too_large", f"at most {MAX_PIXELS} pixels")
    if min(scene.width, scene.height) < MIN_SIDE_PX:
        raise SarError("too_small", f"at least {MIN_SIDE_PX} pixels on each side")
    low, high = PIXEL_RANGE_M
    if not (low <= scene.pixel_width_m <= high and low <= scene.pixel_height_m <= high):
        raise SarError("outside_model_resolution",
                       f"pixel size must be {low:g}-{high:g} m for this model")


def segment(content: bytes, units: Units, water: Water, polarizations: Polarizations,
            loaded: Loaded, config: SarConfig | None = None
            ) -> tuple[Detection, np.ndarray, np.ndarray]:
    """(detection, uint8 candidate-rank mask, uint8 class raster: 0 not oil, 1 oil, 255 invalid)."""
    config = config or SarConfig()
    started = time.perf_counter()
    data = read(content, units, water, polarizations)
    check_model_input(data)
    x = prepare(data.co_db, data.cross_db, data.valid, loaded.mean_db, loaded.std_db)
    probs, tiles = probabilities(x, loaded)
    del x
    label = np.argmax(probs, axis=0)
    oil = (label == OIL) & data.valid
    look_alike_pixels = int(((label == LOOK_ALIKE) & data.valid).sum())
    oil_probability = probs[OIL]
    del probs

    contrast = contrast_db(data.scene, data.co_db, data.valid, config)
    found, rejected, output, below = candidates(data, oil, contrast, config,
                                                probability=oil_probability)
    classes = np.where(data.valid, oil.astype(np.uint8), 255).astype(np.uint8)
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    peak_mb = peak / 1e6 if sys.platform == "darwin" else peak / 1e3
    model = CARD.model_dump(mode="json") | {
        "method_id": METHOD_ID,
        "normalisation": {"mean_db": loaded.mean_db, "std_db": loaded.std_db},
        "tile_px": TILE, "overlap_px": OVERLAP,
        "oil_pixels": int(oil.sum()), "look_alike_pixels_diagnostic": look_alike_pixels,
        "load_s": round(loaded.load_s, 3),
    }
    detector = DetectorInfo(
        kind="pretrained", method_id=METHOD_ID, model=model, device=loaded.device, tiles=tiles,
        runtime_s=round(time.perf_counter() - started, 3), peak_memory_mb=round(peak_mb, 1),
        evaluation_status=EVALUATION_STATUS, experimental=True,
        inference=inference_config(loaded) | {"units": units, "water": water,
                                              "polarizations": data.polarizations},
    )
    detection = Detection(
        method_id=METHOD_ID, config=config, units=units, water=water, crs=data.scene.crs,
        width=data.scene.width, height=data.scene.height,
        pixel_area_m2=data.scene.pixel_width_m * data.scene.pixel_height_m,
        valid_fraction=float(data.valid.mean()), candidates=tuple(found),
        rejected=tuple(rejected), components_below_min_area=below,
        polarizations=data.polarizations, band_descriptions=data.descriptions,
        median_db=data.median_db, warnings=data.warnings, detector=detector,
        semantics=("Model oil-class regions for analyst review, not confirmed oil. The model "
                   "cannot separate look-alikes. " + _evaluation_sentence()),
    )
    return detection, output, classes


def inference_config(loaded: Loaded) -> dict:
    """The settings this result was produced with."""
    from importlib.metadata import version

    return {
        "device": loaded.device, "threads": loaded.threads, "batch": 1, "tile_px": TILE,
        "overlap_px": OVERLAP, "stitching": f"cosine taper, floor {TAPER_FLOOR}",
        "padding": "reflect below one tile", "channels": ["VH", "VV", "VH"],
        "normalisation": {"mean_db": loaded.mean_db, "std_db": loaded.std_db},
        "invalid_fill": "training mean (mean_db)", "class_rule": "argmax; class 2 is oil",
        "candidate_steps": "shared ATLAS components, minimum 0.25 km2",
        "libraries": {name: version(name) for name in
                      ("torch", "segmentation-models-pytorch", "timm")},
    }


def _evaluation_sentence() -> str:
    return f"ATLAS evaluation: {EVALUATION_STATUS}."


__all__ = ["CARD", "CLASSICAL_EVALUATION_STATUS", "METHOD_ID", "Candidate", "Loaded", "check_model_input", "load", "prepare",
           "segment"]
