# Pretrained SAR oil-spill segmentation: selection record

**Selected and integrated (2026-12-14): TideTrace U-Net++** (D99). It is the only candidate whose
weights carry a licence. It is an **experimental option; classical detection is the default**
(D107). It is not shown to outperform the classical detector: on the one independent sample ATLAS
measured, it did worse (see [Evaluation](#evaluation)). It **does not implement verified look-alike
classification**. Every candidate from either detector needs analyst review before it can enter an
investigation.

The earlier record (same day, overnight session) found no usable model. It searched Hugging Face
metadata and Zenodo only, and did not examine the five candidates below.

## Candidates compared

Read from each repository's files at the pinned revision, not only the model card.

| | TideTrace U-Net++ | OilSegSARFormer | OceanWatch | SegFormer-B0 | Neeraksh U-Net |
|---|---|---|---|---|---|
| Source | HF `N-1ACE/tidetrace-oil-unet` @`1e69cb7` | GitHub `su-17-97/oilseg-open` | HF `ThatAnacondaGuy/OceanWatch-Models` @`99c55e6` | GitHub `KrishnanDhalavai/SAR-Oil-Spill-Detection-Segmentation-SegFormer-B0` | HF `goyalharshit18/Neeraksh-oil-detection` @`c6b72ef` |
| Weights available | Yes, 26.6 MB `.pt` | Yes, 116 MB ONNX (Git LFS) | Yes, ONNX + 31 MB data | Yes, 44.8 MB `.pth` | Yes, 293.5 MB `.pth` |
| Licence | **MIT** (card, `LICENSE`) | **None** | **None** (card or GitHub) | **None** | **None** |
| Safe serialization | Pickle with only `OrderedDict`, `_rebuild_tensor_v2`, `FloatStorage`, `LongStorage` (static opcode scan); loads with `weights_only=True` | ONNX | ONNX | Loader uses `weights_only=False`; not tested | Not tested |
| Training data | Zenodo Parts I-III (CC BY 4.0); tile list not published | Undisclosed; paper unpublished | "Sentinel-1 oil spill, look-alike and clean-sea scenes"; source not named | Unnamed image/mask folders | "2,569 scenes"; source not named |
| Preprocessing | In code: sigma0 dB, [VH, VV, VH], checkpoint mean/std | 8-bit RGB PNG, ImageNet mean/std, 384 px | dB scaled per channel to [0, 1] | 8-bit grayscale, 2-98 percentile, 256 px | dB clipped to [-30, 0] |
| Polarization | VV + VH | Not SAR channels (RGB image) | VV + VH; single-pol VV variant | Single grayscale | VV + VH |
| Class semantics | Declares sea, look-alike, oil; **look-alike never trained** (no labels) | Background, low wind, oil, rain cell, sea ice | Binary oil | Binary oil | Binary oil |
| CPU / Apple Silicon | Yes (verified) | ONNX Runtime CPU (not run) | ONNX (not run) | Not run | Not run |
| Author metrics | Val IoU oil 0.889 on tiles from its training archive | mIoU 0.734 on its own test set | Val IoU 0.34 (dual), 0.06 (single-pol) | Not reviewed | Val IoU 0.694 |
| Decision | **Selected** | Rejected: no licence; RGB-image input with no defined mapping from sigma0 | Rejected: no licence | Rejected: no licence; unsafe loader | Rejected: no licence; provenance unclear |

Without a licence, copyright law gives no right to copy or run the weights in ATLAS, however
promising the model. OilSegSARFormer's README promises a later release; recheck then.

## Selected model

| Item | Value |
|---|---|
| Model | TideTrace U-Net++ oil slick segmenter |
| Weights | `huggingface.co/N-1ACE/tidetrace-oil-unet`, revision `1e69cb749a0ad8e453f6c756f7c806bbc61216d9`, `oil_unet_best.pt` |
| SHA-256 | `3cd5d7fdf973df7c547a5032bb02d625e40d93a6f7a77c4e0c536c288f3a112f` (26,644,371 bytes; matches the Hub's LFS record) |
| Retrieval check (closure) | Revision is still the repository head; a fresh fetch by the script into an empty folder was byte-identical; `uv lock --check` passes for `science`, `backend`, `evaluation` (torch 2.15.0, segmentation-models-pytorch 0.6.0, timm 1.0.32) |
| Licence | MIT, Copyright (c) 2026 TideTrace contributors. Training data CC BY 4.0 (Zenodo 8346860, 8253899, 13761290; Trujillo-Acatitla et al.) |
| Architecture | `UnetPlusPlus`, `timm-efficientnet-b0` encoder, 3 output channels, 512 px tiles |
| Normalization | Mean −20.851 dB, standard deviation 9.393 dB (stored in the checkpoint) |
| Runtime libraries | PyTorch 2.15.0, segmentation-models-pytorch 0.6.0, timm 1.0.32 (`science` extra `ml`) |
| Storage | `models/` (ignored by Git), installed by `scripts/fetch_sar_model.py`, which refuses a file whose SHA-256 differs |

**Loading** (`atlas_science.sar_model.load`): size and SHA-256 check; `torch.load(weights_only=True)`;
metadata must match the pin; network built locally with `encoder_weights=None` and
`HF_HUB_OFFLINE=1` (nothing is downloaded); `load_state_dict(strict=True)`, 492 tensors. No code
from the model repositories is imported or executed; the preprocessing was reimplemented and
checked against the upstream functions in a test.

**Preprocessing**, as in the code that produced the weights: bands identified by declaration, not by
brightness (a VH median not below VV only raises a warning, D106); channels [VH, VV, VH]; invalid pixels set to the training mean; standardized; 512 px
tiles with 64 px overlap and cosine-tapered stitching; argmax. Upstream sorts bands by median
brightness instead; ATLAS requires declared bands and refuses a VH band that is not darker than VV,
so the two orders agree on every accepted input. Upstream's closing step is replaced by ATLAS's
shared candidate steps.

**Class semantics.** The checkpoint has three output channels, but the training masks contained no
look-alike pixels (`unsupervised_classes: [1]`, `iou_lookalike: NaN`). ATLAS exposes two classes,
not-oil and oil, and reports look-alike pixel counts only as a diagnostic. On every input run so
far the count was 0.

**Device.** CPU only. MPS is available on this M1 and about 5x faster (9 tiles: 1.35 s against
6.88 s), but on real Sentinel-1 input its probabilities differed from CPU by up to 0.0092 and 0.005%
of pixels changed class. Results would depend on the device, so MPS is not used (D102).

## Real-scene test

See [docs/evaluation/sar_real_mc20/](../docs/evaluation/sar_real_mc20/README.md).

**Artefact review (D108).** The model fills no-data with its training mean (−20.85 dB). On the real
MC20 scene (VV median −24.8 dB) that fill is brighter than the sea, so sea beside it looks dark.
Oil-class share of valid pixels: 52% within 500 m of no-data, 49% at 0.5-2 km, 21% at 2-5 km, 7%
beyond 5 km; by tile, 8% in tiles under 10% no-data, 37% at 10-50%, 63% over 50% (overlapping tiles
count some pixels twice). The straight edges follow the 512 px tile grid. The evaluated
implementation is unchanged. A remedy (for example a scene-level fill or skipping mostly-invalid
tiles) would be a different method and needs its own version and evaluation. NGA-Spill tiles have
no no-data, so the evaluation below is not affected by this artefact.

## Evaluation

[docs/evaluation/sar_nga_spill.md](../docs/evaluation/sar_nga_spill.md), original results kept.
60 tiles: model oil IoU 0.231 (precision 1.000, recall 0.231); classical IoU 0.376 (precision
0.749, recall 0.430). The model did not outperform the classical detector.

Disclosed gaps: the publisher does not state the tiles' calibration, thermal-noise handling or
filtering (values fit sigma0 in dB); image-level overlap with the model's training data is
unverified; false alarms on clean scenes (all sampled tiles contain oil) and on look-alikes (no
labels) are NOT EVALUATED; one region only.

## Attribution

- Model: TideTrace contributors, MIT. <https://huggingface.co/N-1ACE/tidetrace-oil-unet>
- Model training data: Trujillo-Acatitla, R., Tuxpan-Vargas, J., Ovando-Vázquez, C.,
  Monterrubio-Martínez, E. Sentinel-1 SAR oil spill image dataset, Parts I-III. Zenodo,
  CC BY 4.0. 10.5281/zenodo.8346860, 10.5281/zenodo.8253899, 10.5281/zenodo.13761290.
- Evaluation data: Lateef, L. O. et al. NGA-Spill: Sentinel-1 SAR Oil Spill Image Dataset. Zenodo,
  CC BY 4.0. 10.5281/zenodo.20111599.
- Real scene: contains modified Copernicus Sentinel data 2023, via Microsoft Planetary Computer
  (host; ESA is the licensor). The Copernicus legal notice (Regulation (EU) No 1159/2013) permits
  reproduction, distribution, communication to the public and modification, without warranty,
  with that notice on modified data (D109).
