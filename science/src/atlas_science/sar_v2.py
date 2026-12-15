"""Experimental supervised SAR oil segmentation, `atlas-sar/v2` (D124). EXPERIMENTAL.

Trained by ATLAS on Garcia-INPE Cantarell tiles (Sentinel-1 VV sigma0 dB, thermal noise removed,
about 20 m pixels; CC BY 4.0). Separately versioned: the classical detectors and TideTrace are
unchanged, and classical stays the default.

Representation, identical in training and deployment:
- one co-polarized band (VV) in sigma0 dB; VH is not used;
- scenes are resampled to the 20 m model grid by block-averaging linear power over valid pixels
  (a block is valid when at least half of its pixels are), predictions are repeated back to the
  scene grid;
- input channels: [standardized clipped VV dB, standardized local contrast (VV dB minus its
  valid-weighted 3 km mean, clipped to +-15 dB), validity]; invalid pixels are 0 in channels 0-1.
  The contrast channel was added after an absolute-dB network marked whole low-wind validation
  scenes as oil (D124);
- tiled inference (256 px, 64 px cosine overlap) with tiles weighted by their valid fraction and
  tiles without valid pixels skipped;
- sigmoid oil probability; the oil threshold is stored in the checkpoint (chosen on validation).

Weights are stored outside Git and loaded with `weights_only=True` after a SHA-256 check.
The output is a candidate for analyst review: no look-alike class is learned and probabilities
are not calibrated confidence.
"""

import hashlib
import resource
import sys
import time
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict

from atlas_science.sar import (
    Detection,
    DetectorInfo,
    Polarizations,
    SarConfig,
    SarError,
    Units,
    Water,
    candidates,
    contrast_db,
    read,
)
from atlas_science.sar_experimental import diagnostics, edge_distance

PIXEL_M = 20.0
TILE = 256
OVERLAP = 64
CLIP_DB = (-40.0, 5.0)
CONTRAST_WINDOW_M = 3000.0
CONTRAST_CLIP_DB = 15.0
CHANNELS = 3
BORDER_PX = 32
STATUS = "EXPERIMENTAL: see docs/evaluation/sar_v2/ for measured results"
Arch = Literal["tinyunet", "unet_effb0"]


def build(arch: Arch, pretrained_encoder: bool = False):
    """The network for `arch`. ImageNet encoder weights only when training (timm, Apache-2.0)."""
    import torch
    from torch import nn

    if arch == "unet_effb0":
        import segmentation_models_pytorch as smp

        return smp.Unet(encoder_name="tu-efficientnet_b0", in_channels=CHANNELS, classes=1,
                        encoder_weights="imagenet" if pretrained_encoder else None)

    def double(i, o):
        return nn.Sequential(nn.Conv2d(i, o, 3, padding=1, bias=False), nn.BatchNorm2d(o),
                             nn.ReLU(inplace=True), nn.Conv2d(o, o, 3, padding=1, bias=False),
                             nn.BatchNorm2d(o), nn.ReLU(inplace=True))

    class TinyUNet(nn.Module):
        """Two-level U-Net after Garcia-INPE `pipeline_ml/scripts/model.py` (CC BY 4.0)."""

        def __init__(self, base: int = 32):
            super().__init__()
            self.enc1, self.enc2 = double(CHANNELS, base), double(base, base * 2)
            self.bottleneck = double(base * 2, base * 4)
            self.up2 = nn.ConvTranspose2d(base * 4, base * 2, 2, stride=2)
            self.dec2 = double(base * 4, base * 2)
            self.up1 = nn.ConvTranspose2d(base * 2, base, 2, stride=2)
            self.dec1 = double(base * 2, base)
            self.head = nn.Conv2d(base, 1, 1)
            self.pool = nn.MaxPool2d(2)

        def forward(self, x):
            e1 = self.enc1(x)
            e2 = self.enc2(self.pool(e1))
            b = self.bottleneck(self.pool(e2))
            d2 = self.dec2(torch.cat([self.up2(b), e2], 1))
            return self.head(self.dec1(torch.cat([self.up1(d2), e1], 1)))

    return TinyUNet()


def local_contrast(vv_db: np.ndarray, valid: np.ndarray) -> np.ndarray:
    """VV dB minus its valid-weighted mean over a CONTRAST_WINDOW_M square (model grid)."""
    from scipy import ndimage

    size = int(round(CONTRAST_WINDOW_M / PIXEL_M)) | 1
    w = valid.astype(np.float32)
    total = ndimage.uniform_filter(np.where(valid, vv_db, 0.0).astype(np.float32), size,
                                   mode="constant")
    count = ndimage.uniform_filter(w, size, mode="constant")
    local = total / np.maximum(count, 1e-6)
    return np.where(valid & (count > 0), vv_db - local, 0.0).astype(np.float32)


def normalize(vv_db: np.ndarray, contrast: np.ndarray, valid: np.ndarray, mean_db: float,
              std_db: float, contrast_std_db: float) -> np.ndarray:
    """(3, h, w) float32 model input."""
    x0 = (np.clip(vv_db, *CLIP_DB) - mean_db) / std_db
    x1 = np.clip(contrast, -CONTRAST_CLIP_DB, CONTRAST_CLIP_DB) / contrast_std_db
    return np.stack([np.where(valid, x0, 0.0), np.where(valid, x1, 0.0),
                     valid.astype(np.float32)]).astype(np.float32)


def features(vv_db: np.ndarray, valid: np.ndarray, meta: dict) -> np.ndarray:
    return normalize(vv_db, local_contrast(vv_db, valid), valid, meta["mean_db"],
                     meta["std_db"], meta["contrast_std_db"])


def to_model_grid(vv_db: np.ndarray, valid: np.ndarray, pixel_m: float
                  ) -> tuple[np.ndarray, np.ndarray, int]:
    """Block-average linear power to about PIXEL_M; returns (dB, valid, factor)."""
    factor = max(1, int(round(PIXEL_M / pixel_m)))
    if factor == 1:
        return vv_db, valid, 1
    h, w = vv_db.shape
    hp, wp = -h % factor, -w % factor
    power = np.pad(np.where(valid, 10.0 ** (vv_db / 10.0), 0.0), ((0, hp), (0, wp)))
    count = np.pad(valid.astype(np.float32), ((0, hp), (0, wp)))
    shape = (power.shape[0] // factor, factor, power.shape[1] // factor, factor)
    total, n = power.reshape(shape).sum((1, 3)), count.reshape(shape).sum((1, 3))
    ok = n >= 0.5 * factor * factor
    with np.errstate(divide="ignore", invalid="ignore"):
        db = np.where(ok, 10.0 * np.log10(np.maximum(total, 1e-12) / np.maximum(n, 1)), 0.0)
    return db.astype(np.float32), ok, factor


def from_model_grid(values: np.ndarray, factor: int, shape: tuple[int, int]) -> np.ndarray:
    if factor == 1:
        return values
    return np.repeat(np.repeat(values, factor, 0), factor, 1)[:shape[0], :shape[1]]


def _taper() -> np.ndarray:
    ramp = 0.5 * (1.0 - np.cos(np.linspace(0.0, np.pi, OVERLAP, dtype=np.float32)))
    ramp = np.maximum(ramp, 0.05)
    weight = np.ones(TILE, dtype=np.float32)
    weight[:OVERLAP], weight[-OVERLAP:] = ramp, ramp[::-1]
    return np.outer(weight, weight)


def _positions(length: int) -> list[int]:
    if length <= TILE:
        return [0]
    found = list(range(0, length - TILE + 1, TILE - OVERLAP))
    if found[-1] != length - TILE:
        found.append(length - TILE)
    return found


def probability(network, x: np.ndarray, device: str = "cpu") -> tuple[np.ndarray, int]:
    """Stitched sigmoid oil probability (h, w) of a normalized (3, h, w) array."""
    import torch

    _, h, w = x.shape
    if h < TILE or w < TILE:  # pad with invalid (zeros in both channels)
        x = np.pad(x, ((0, 0), (0, max(0, TILE - h)), (0, max(0, TILE - w))))
    _, height, width = x.shape
    total = np.zeros((height, width), dtype=np.float32)
    weight = np.zeros((height, width), dtype=np.float32)
    window, used = _taper(), 0
    with torch.no_grad():
        for r in _positions(height):
            for c in _positions(width):
                support = float(x[-1, r:r + TILE, c:c + TILE].mean())
                if support == 0:
                    continue
                t = torch.from_numpy(np.ascontiguousarray(x[None, :, r:r + TILE, c:c + TILE]))
                p = torch.sigmoid(network(t.to(device)))[0, 0].float().cpu().numpy()
                total[r:r + TILE, c:c + TILE] += p * window * support
                weight[r:r + TILE, c:c + TILE] += window * support
                used += 1
    out = np.where(weight > 0, total / np.maximum(weight, 1e-6), 0.0)
    return out[:h, :w] * (x[-1, :h, :w] > 0), used


class Loaded(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    network: object
    meta: dict
    sha256: str
    load_s: float

    @property
    def method_id(self) -> str:
        return f"atlas-sar/v2-{self.meta['arch']}@{self.sha256[:7]}"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def load(path: Path, expected_sha256: str | None = None, threads: int = 4) -> Loaded:
    """Verify (when a pin is given) and load a v2 checkpoint on the CPU."""
    started = time.perf_counter()
    path = Path(path)
    if not path.is_file():
        raise SarError("model_missing", "the v2 model file is not installed")
    digest = sha256_file(path)
    if expected_sha256 is not None and digest != expected_sha256:
        raise SarError("model_integrity", "the model file does not match its pinned SHA-256")
    try:
        import torch
    except ImportError:
        raise SarError("model_dependencies", "torch missing") from None
    try:
        blob = torch.load(path, map_location="cpu", weights_only=True)
    except Exception as error:
        raise SarError("unsafe_checkpoint", f"restricted loading failed: {type(error).__name__}"
                       ) from None
    meta = blob.get("meta", {}) if isinstance(blob, dict) else {}
    if meta.get("method_family") != "atlas-sar/v2" or meta.get("arch") not in (
            "tinyunet", "unet_effb0") or "state_dict" not in blob:
        raise SarError("unexpected_checkpoint", "not an atlas-sar/v2 checkpoint")
    torch.set_num_threads(max(1, threads))
    network = build(meta["arch"])
    network.load_state_dict(blob["state_dict"], strict=True)
    network.eval()
    return Loaded(network=network, meta=meta, sha256=digest,
                  load_s=time.perf_counter() - started)


def oil_probability(vv_db: np.ndarray, valid: np.ndarray, pixel_m: float, loaded: Loaded
                    ) -> tuple[np.ndarray, int]:
    """Oil probability on the scene grid; 0 where invalid."""
    grid_db, grid_valid, factor = to_model_grid(vv_db, valid, pixel_m)
    x = features(grid_db, grid_valid, loaded.meta)
    p, tiles = probability(loaded.network, x)
    return from_model_grid(p, factor, vv_db.shape) * valid, tiles


def segment(content: bytes, units: Units, water: Water, polarizations: Polarizations,
            loaded: Loaded, config: SarConfig | None = None
            ) -> tuple[Detection, np.ndarray, np.ndarray]:
    """(detection, uint8 candidate-rank mask, uint8 class raster: 0 not oil, 1 oil, 255 invalid)."""
    config = config or SarConfig()
    started = time.perf_counter()
    data = read(content, units, water, polarizations)
    scene = data.scene
    pixel_m = float(np.sqrt(scene.pixel_width_m * scene.pixel_height_m))
    if not 5.0 <= pixel_m <= 40.0:
        raise SarError("outside_model_resolution", "pixel size must be 5-40 m for this model")
    p, tiles = oil_probability(data.co_db, data.valid, pixel_m, loaded)
    oil = (p >= loaded.meta["threshold"]) & data.valid
    contrast = contrast_db(scene, data.co_db, data.valid, config)
    found, rejected, mask, below = candidates(data, oil, contrast, config, probability=p)
    distance = edge_distance(data.valid)
    diag = diagnostics(data, mask, found, distance, BORDER_PX)
    classes = np.where(data.valid, oil.astype(np.uint8), 255).astype(np.uint8)
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    peak_mb = peak / 1e6 if sys.platform == "darwin" else peak / 1e3
    meta = loaded.meta
    detector = DetectorInfo(
        kind="pretrained", method_id=loaded.method_id,
        model={"method_id": loaded.method_id, "sha256": loaded.sha256, "arch": meta["arch"],
               "training": meta.get("training", {}), "trained_by": "ATLAS"},
        device="cpu", tiles=tiles, runtime_s=round(time.perf_counter() - started, 3),
        peak_memory_mb=round(peak_mb, 1), evaluation_status=meta.get("evaluation_status", STATUS),
        experimental=True,
        inference={"units": units, "water": water, "polarizations": data.polarizations,
                   "channels": ["VV dB standardized", "VV local contrast (3 km)",
                                "validity"], "pixel_m": PIXEL_M,
                   "resampling": "linear-power block mean, half-valid rule; nearest back",
                   "normalisation": {"mean_db": meta["mean_db"], "std_db": meta["std_db"],
                                     "contrast_std_db": meta["contrast_std_db"],
                                     "clip_db": list(CLIP_DB)},
                   "tile_px": TILE, "overlap_px": OVERLAP,
                   "stitching": "cosine taper weighted by tile valid fraction",
                   "threshold": meta["threshold"], "candidate_diagnostics": diag,
                   "oil_pixels": int(oil.sum()),
                   "oil_pixels_within_border": int((oil & (distance <= BORDER_PX)).sum())},
    )
    detection = Detection(
        method_id=loaded.method_id, config=config, units=units, water=water, crs=scene.crs,
        width=scene.width, height=scene.height,
        pixel_area_m2=scene.pixel_width_m * scene.pixel_height_m,
        valid_fraction=float(data.valid.mean()), candidates=tuple(found),
        rejected=tuple(rejected), components_below_min_area=below,
        polarizations=data.polarizations, band_descriptions=data.descriptions,
        median_db=data.median_db, warnings=data.warnings, detector=detector,
        semantics=("EXPERIMENTAL ATLAS-trained VV model. Oil-probability regions for analyst "
                   "review, not confirmed oil; look-alikes are not classified."))
    return detection, mask, classes
