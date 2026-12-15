# SAR phase 2: pretrained model qualification (D123)

**Status: no candidate qualified; nothing was run or integrated.** Detection validation stays
PARTIAL, attribution validation FAILED, MVP acceptance NOT MET. Details:
`research/SAR_MODEL_QUALIFICATION.md`; evidence: `qualification.json`.

| Candidate | Weights | Licence | sigma0 dB input | Outcome |
|---|---|---|---|---|
| OilSegSARFormer | Yes (116 MB ONNX) | None | No (8-bit RGB) | Blocked |
| Neeraksh U-Net | Yes (294 MB) | None | Yes | Blocked |
| DeepLabV3 (jinhonav) | No | MIT (code) | Yes | Blocked |
| SegFormer-B0 | Yes (45 MB) | None | No (8-bit) | Blocked |

Not run, because no model qualified: upstream reproduction, ONNX Runtime on arm64, runtime and
memory, the ATLAS adapter, the four-detector comparison, and the MC20 and Florida outputs.

## Independent benchmark

Trujillo-Acatitla Part III (Zenodo 13761290, CC BY 4.0; 150 oil, 150 clean, 150 look-alike) is a
single solid 7z stream: the full 9.86 GB must be downloaded (about 5 h at the measured
0.53 MB/s) to obtain any balanced subset. It is training data for TideTrace, so it can only
measure the classical detectors independently. Not downloaded; awaiting approval.
