# Attribution study x1 (final sprint, D120-D122)

**Synthetic data only. The original V3 method is unchanged and remains the approved methodology. Validation: FAILED, also after x1.**

## Protocol

1. Fresh seeds were registered before any run (`evaluation/seeds_x1.toml`), from a copied generator (`generate_x1`). The x1dev split has 20 cases and x1heldout 29.
   - Families: F02 (6+4 dense traffic), F03, F04, F06, F07a, F07b.
   - x1dev includes 9 source-present cases; x1heldout includes 14.
2. On x1dev: 12 configurations × seeds 1-3, through the same services as a job. Each was compared with baselines B1-B4 and with the ablations without forward testing and without temporal support. The inference process never read truth.
3. The selection was frozen in `selection.json`, with one primary hypothesis.
4. x1heldout was generated, run once and scored once by `atlas_evaluation.score_x1`, which reuses the frozen scorer's rules.

Raw data: `metrics_x1dev.json`, `metrics_x1heldout.json`, `stability_*.json`. Tables: `python3 scripts/evaluation/x1_report.py x1heldout`.

## Development findings (n = 9 source-present, 20 cases)

- **Member count matters; particles per member do not.** With about 1,000 particles in total:
  - 40 members give R@1 5/9 and MRR 0.71 on seed 1; the original gets 4/9 and 0.63.
  - 10 members × 400 particles, or 40-80 members × 100 particles, give no ranking gain.
- **Stratified (Latin hypercube) sampling** is no better than independent sampling at 40-80 members, and worse at 10 members.
- **500 m grid:** no ranking gain, about 4× runtime. **1,000 forward particles:** no gain.
- **Forward consistency:** on x1dev, removing it raised the original's R@1 from 4/9 to 5/9, and peak-only (B4) equalled or beat full ATLAS.
- **Multi-seed consensus decisions** cut false leads to 0-1 of 20, but also correct leads to 0/9, with 19-20 of 20 abstaining.

## Held-out (29 cases; 14 source-present)

| Configuration | Rule | R@1 | R@3 | MRR | False lead | Correct lead | Abstain | Expected state | False lead, unknown-source cases |
|---|---|---|---|---|---|---|---|---|---|
| V3 original | seed 1 | 4/14 | 14/14 | 0.58 | 8/29 | 0/14 | 21/29 | 7/19 | 5/11 |
| V3 original | consensus | 2/14 | 13/14 | 0.48 | 6/29 | 0/14 | 23/29 | 8/19 | 5/11 |
| 40 members | seed 1 | 4/14 | 11/14 | 0.57 | 8/29 | 0/14 | 21/29 | 10/19 | 6/11 |
| **40 members (primary)** | **consensus** | **5/14** | **13/14** | **0.66** | **6/29** | **0/14** | 23/29 | 11/19 | 5/11 |
| 40 members | consensus, F ≥ 0.2 | 5/14 | 13/14 | 0.66 | 4/29 | 0/14 | 25/29 | 13/19 | 3/11 |
| 40 members | consensus, F ≥ 0.3 | 5/14 | 13/14 | 0.66 | 0/29 | 0/14 | 29/29 | 17/19 | 0/11 |
| 80 members | seed 1 | 4/14 | 12/14 | 0.61 | 6/29 | 0/14 | 23/29 | 12/19 | 5/11 |
| 80 members | consensus | 6/14 | 13/14 | 0.68 | 6/29 | 0/14 | 23/29 | 11/19 | 5/11 |

Baselines on the same held-out cases (MRR): B1 nearest at observation 0.17; B2 historical proximity 0.46 (R@1 4/14); B3 deterministic 0.47; B4 peak only 0.43 (original seed 1), 0.53 (40 members).

Ablations of the original, seed 1:
- Without forward testing: MRR 0.52 (R@1 2/14).
- Without temporal support: MRR 0.50.
- On held-out, forward testing helped slightly; on x1dev it hurt slightly. **Its value is not demonstrated.**

Origin reconstruction (peak cell to release path), median / max:
- Original: 1.55 / 6.31 km.
- 40-member consensus: 1.48 / 5.43 km.

Seed stability (held-out, seeds 1-3):

| Configuration | Decision agrees | Leader agrees | Supported set agrees | Min 90% region IoU (median) |
|---|---|---|---|---|
| V3 original | 19/29 | 15/29 | 24/29 | 0.25 |
| 40 members | 21/29 | 18/29 | 22/29 | 0.44 |
| 80 members | 24/29 | 19/29 | 26/29 | 0.49 |

Runtime: about 2.6-2.9 s per run; consensus runs three seeds.

## Conclusion

- **Primary hypothesis: met, but weak.** MRR rose from 0.58 to 0.66 with false leads 8 → 6 of 29. That is one or two cases out of 14 and inside noise at this sample size.
- **Stability:** more members clearly stabilise the origin region and the leader.
- **Decisions are not fixed:**
  - No configuration produced a correct supported lead (0/14 everywhere).
  - Unknown-source cases still get false leads (F03 3/5, F07b 2/3).
  - The only rule with zero false leads abstains in every case, which is not a successful attribution method.
- **Validation remains FAILED.** x1 stays experimental; the approved method is unchanged. A follow-up worth testing is 40-80 members in the approved method with a new held-out set, and a decision rule that needs evidence beyond the leading score (for example a null comparison against time-shifted tracks).
- Not covered: AIS gaps beyond F04's silent window, real-world cases, and an independent generator.
