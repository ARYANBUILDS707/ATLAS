# SAR model qualification, phase 2 (2026-12-15)

Branch `feature/scientific-improvement` at `92480c0`. **Result: no candidate qualifies.** No new
model was downloaded, run or integrated. TideTrace `@1e69cb7` and the classical detectors are
unchanged; classical stays the default. Evidence: `docs/evaluation/sar_phase2/qualification.json`.

All checks read upstream metadata and source as text (GitHub API, Hugging Face API, Crossref,
Zenodo API). No upstream script was executed. Author metrics below are author-reported, not ATLAS
measurements.

## Gates

A candidate must pass all of them before any download or inference in ATLAS:
1. A licence that grants use of the weights.
2. Published weights.
3. A documented training-time representation that sigma0 dB can be mapped to without guessing.
4. Training data that is known, so independence from the evaluation data can be judged.

## Candidates

| | OilSegSARFormer | Neeraksh U-Net | DeepLabV3 (jinhonav) | SegFormer-B0 |
|---|---|---|---|---|
| Source, pinned | GitHub `su-17-97/oilseg-open` @`152f23e` | HF `goyalharshit18/Neeraksh-oil-detection` @`c6b72ef` | GitHub `jinhonav/SAR_Oil_Spill_Segmentation_Deeplearning` (main) | GitHub `KrishnanDhalavai/SAR-Oil-Spill-Detection-Segmentation-SegFormer-B0` (main) |
| Weights | Yes: `oilsegsarformer.onnx`, Git LFS, 116,194,907 B, SHA-256 `dd8a823b…c51a` (LFS pointer; batch API offers download) | Yes: `best_joint_unet_resnet34.pth`, 293,503,883 B, SHA-256 `93a7fec8…e877` | **No**: notebooks only; README names `DeeplabV3_baseline.pth` and `DeeplabV3_finetuned.pth` as training outputs | Yes: `checkpoints/best_dice.pth`, 44.8 MB |
| Licence | **None**: no LICENSE file, GitHub `license: null`, no issues. Paper (Lyu, Su, Grecos, Ren, Mar. Pollut. Bull., 2027) under Elsevier subscription/TDM terms | **None**: no licence field on the card; no licensed repository by the author | **MIT** for code (2026, jinhonav); datasets keep their own terms | **None** |
| Input | 8-bit RGB images (PNG/JPEG), resized to 384 px, `/255` then ImageNet mean/std; fixed 384×384, NCHW, 3 channels (`scripts/infer_onnx.py`) | VV/VH dB clipped to [-30, 0], scaled to [0, 1] (card) | Sigma0 VV dB, 256 px (README) | 1-channel 8-bit grayscale, 2-98 percentile (p_low 14, p_high 235), 256 px |
| Output | 5 classes: 0 background, 1 low wind, 2 oil, 3 rain cell, 4 sea ice; argmax | Binary oil at 0.5 | Binary | Binary |
| Training data | Undisclosed in repo; paper not readable (ScienceDirect 403) | "2,569 Oil, No-Oil and Lookalike scenes": one fewer than Trujillo-Acatitla Parts I-II (1,200 + 685 + 685), so probably that data; not confirmed | Refined SOS + DARTIS + CSIRO OSD hard negatives | Not named |
| Author metrics | mIoU 0.7343; oil IoU 0.6615 (546 images, its own test set, GPU) | Val IoU 0.6942, Dice 0.8195 | Figures only | Test Dice 0.899, IoU 0.817 (462 samples, own split) |
| Decision | **Blocked: no licence.** Also incompatible: trained on 8-bit images with no defined mapping from sigma0 dB | **Blocked: no licence**; provenance unconfirmed | **Blocked: no weights.** Training is out of scope | **Blocked: no licence**; 8-bit input; loader uses `weights_only=False` (M4.2 record) |

Without a licence, copyright gives no right to copy or run the weights, so ATLAS does not
download them. ONNX Runtime CPU on arm64, runtime, memory and the upstream reproduction run
(546 images) were therefore **NOT RUN**; the reproduction is still the first test to run if a
licence appears. OilSegSARFormer's README promises a full release after publication.

## Further search

A Hugging Face search ("oil spill" variants, 34 models) found 16 with MIT or Apache-2.0 tags.
None documents training data or preprocessing. Those that state an input use RGB JPEGs; one is a
classifier, one an LLM adapter. Many are Keras files, which can embed executable layers. **None
qualifies** under gates 3-4.

## Benchmark: Trujillo-Acatitla Part III

Zenodo 13761290, CC BY 4.0. 150 oil, 150 clean-water and 150 look-alike scenes; 2048×2048×2
float32 sigma0 dB TIFFs (33.6 MB each) with masks (oil = 1; clean and look-alike masks all 0).

- **Archive:** one 9.86 GB `.7z`, a **single solid LZMA block** of 17.0 GB (verified from the
  archive header via HTTP range requests and a sparse local file). Individual files cannot be
  extracted remotely.
- **Stream order:** oil images, clean images, look-alike images, then masks (oil masks start at
  15.74 GB of 17.0). Any balanced subset needs the whole download.
- **Cost:** about 0.53 MB/s measured, so about 5 hours. Disk: 10 GiB free; a streaming extractor
  can keep only the chosen scenes.
- **Independence:** TideTrace was trained on Parts I-III (tile list unpublished), so Part III is
  **not independent for TideTrace**. Neeraksh probably used Parts I-II. For the classical
  detectors (no training; multi-scale thresholds chosen on NGA-Spill) it is independent.
  Filenames carry no acquisition ID; overlap between crops must be checked from GeoTIFF tags
  after download.

## Recommendation

Do not integrate any of these models. The useful next step is not a new model: it is measuring
clean-water and look-alike false alarms of the existing classical detectors on Part III, which
ATLAS has never measured. That needs the 5-hour download and the owner's approval.
