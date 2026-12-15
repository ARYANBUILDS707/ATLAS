# ATLAS evaluation results (M5.1)

**Synthetic data only. Scientific validation: FAILED. MVP acceptance: NOT MET.**
Nothing here is evidence of real-world accuracy.

Raw numbers: `metrics_dev.json`, `metrics_heldout.json`, `sensitivity.json`, `freeze.json`.

## Protocol

- Methodology `atlas-v3/config-1.2/rules-c18`, seed 1. Code, configuration and fixture hashes were
  written to `freeze.json` before held-out inference, which ran once. No threshold changed after.
- Inference ran through the real API and job. The process was denied all reads of `evaluation/` by
  macOS `sandbox-exec`. A separate scorer with no solver code compared predictions with truth.
- The analyst review was accepted automatically, so review as a safeguard against look-alikes was
  **not** exercised.
- "Source-present" (ranking denominator): a vessel source that reports AIS and is not expected to
  remain unknown. Ties count against the true source.
- The first freeze attempt was redone before any held-out case ran: its check needed to read the
  scorer, which the sandbox denies. The scorer now checks its own hash.

## Held-out (16 cases: F02×6, F03×3, F04×2, F06×3, F07×2)

| Method | Recall@1 | Recall@3 | MRR | Source not ranked |
|---|---|---|---|---|
| ATLAS (R) | 4/9 | 8/9 | 0.66 | 0 |
| Ablation: no forward test | 4/9 | 8/9 | 0.66 | 0 |
| Ablation: no temporal support | 4/9 | 8/9 | 0.66 | 0 |
| B1 nearest at observation | 0/9 | 1/9 | 0.19 | 0 |
| B2 historical proximity (5 km) | 1/9 | 2/9 | 0.28 | 1 |
| B3 deterministic backtrack | 0/9 | 7/9 | 0.37 | 0 |
| B4 ensemble, peak only | 4/9 | 8/9 | 0.64 | 0 |

**Forward testing and temporal support changed no ranking metric.** ATLAS is barely different from
peak-only matching (B4). Nine cases cannot separate methods that differ by one case.

| Decision measure | Result |
|---|---|
| Decisions | AMBIGUOUS 10, SUPPORTED_LEADS 4, UNKNOWN_SOURCE 2 |
| **False supported lead** | **3/16** (F03: 1 of 3; F07: 2 of 2) |
| Correct supported lead | 1/9 |
| Abstention / unknown / ambiguous | 12/16 · 2/16 · 10/16 |
| Expected state met | 4/10 (F06 3/3, F04 1/2, F03 0/3, F07 0/2) |
| Job failures / blocked | 0/16 · 0 |

| Reconstruction measure | Result |
|---|---|
| Origin error, peak cell to release path (n=15) | median 1.72 km, max 3.51 km |
| 50% region contains the release midpoint | 9/15, median area 33 km² |
| 90% region contains the release midpoint | 15/15, median area 85 km² |
| Release-time error of the true source's peak (n=9) | 0 min in all |
| Release-time error of the top-ranked vessel (n=9) | median 0, mean 50, max 185 min |
| Job run time (n=16) | median 3.3 s, max 4.5 s |

## Development (12 cases, 9 runs, 3 blocked by preflight)

| Method | Recall@1 | Recall@3 | MRR |
|---|---|---|---|
| ATLAS, B4 and both ablations | 1/5 | 5/5 | 0.57 |
| B1 | 0/5 | 1/5 | 0.21 |
| B2 | 1/5 | 3/5 | 0.46 |
| B3 | 3/5 | 4/5 | 0.75 |

False supported leads 1/12; correct 0/5. B3 beat ATLAS at Recall@1 here and lost on held-out.
Repeating each run gave byte-identical numeric artifacts and the same decision (9/9).

## Sensitivity (development, 9 runs, one change at a time)

| Change | Decision changed | Leader changed | Order changed | Eligibility changed | Lowest 90% region IoU |
|---|---|---|---|---|---|
| 500 particles | 0 | 2 | 4 | 2 | 0.59 |
| 2000 particles | 0 | 2 | 2 | 0 | 0.69 |
| 20 members | 1 | 2 | 4 | 1 | 0.42 |
| 300 s step | 0 | 3 | 3 | 0 | 0.71 |
| Seed 2 | 3 | 4 | 7 | 4 | 0.09 |
| Seed 3 | 4 | 6 | 6 | 3 | 0.12 |
| 1 km smoothing | 1 | 1 | 4 | 2 | 0.49 |

No variant failed. Within the baseline runs, rank weights or tolerance radius flipped the ranking
in 3 of 9 and changed eligibility in 3 of 9.

**The results depend strongly on the random seed.** Ten members sample windage and current bias too
coarsely for the far end of a 12 h backtrack (a likely cause, not tested). Not tried: more members with more seeds together.
Sensitivity was not run on held-out cases.

## Acceptance matrix

| Item | Status | Basis |
|---|---|---|
| F01 | PASS | Analytic and stationary behaviour (M2.1). Both development F01 cases end `UNKNOWN_SOURCE` |
| F02 | PASS | Measured, as V3 asks. Accuracy is weak: Recall@1 4/6 held-out |
| F03 | **FAIL** | Held-out: 1 of 3 false supported lead; 0 of 3 `UNKNOWN_SOURCE` |
| F04 | PASS | No supported lead (held-out 2/2, development 1/1); 1 held-out is `AMBIGUOUS`, not unknown |
| F05 | PASS | 3 development cases blocked; there is no held-out F05 case |
| F06 | PASS | Held-out 3/3 and development `AMBIGUOUS`, alternatives listed |
| F07 | **FAIL** | Held-out: 2 of 2 `SUPPORTED_LEADS` with no vessel source |
| B1-B4 | PASS | Run on identical cases (above) |
| AC01-AC04 | PASS | Unit and API tests |
| AC05 | PARTIAL | No extrapolation; F04 refused; a wrong-time vessel was supported in development F03 |
| AC06 | PASS | 9/9 repeats identical, same platform and locked versions |
| AC07 | PASS | Mask tests |
| AC08 | PASS | All listed variations run and rank flips reported; the results are unstable |
| AC09 | **FAIL** | Unknown fixtures forced a source (F03, F07) |
| AC10 | PASS | Tamper tests; browser tests of timeline and job status |
| AC11 | PARTIAL | 28 cases end to end on the target laptop, no job failures; network not physically disabled |

## Targets (V3 p16: aims, not guarantees)

Recall@3 ≥ 80% on source-present held-out: 8/9, met on nine cases. Core job < 120 s: met.

## What these results do not show

One generator, written in the same repository by the same author as the inference. Open water,
moderate mismatch inside the ensemble's own ranges, sparse traffic, no satellite detection step.
The held-out set is now used: a changed method needs a new held-out set.
