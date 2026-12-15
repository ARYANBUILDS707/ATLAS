# Physics-aware SAR detection (2026-12-15, D126)

Branch `feature/scientific-improvement`, uncommitted. No neural network trained; no checkpoint
searched; no large dataset downloaded. Original detectors, results and weights unchanged and
still the defaults. Detection validation PARTIAL; attribution validation FAILED; MVP acceptance
NOT MET. Numbers: `docs/evaluation/sar_physics/`.

## 1. Polarization validity (approved)

`sar.read(..., validity="per_channel")`: `valid` is VV validity; VH keeps its own mask
(`valid_cross`) and stays NaN where missing. The default `"intersection"` is the evaluated
behaviour. Classical and classical x1 accept `validity=`; per-channel results carry the method
suffix `+vv-validity-1`. TideTrace keeps the intersection (common VV/VH support).
- Tests: `test_sar_validity.py` (4) and the reader test of D125.
- Equivalence on noise-retained input: identical masks on MC20 and Florida for both detectors.

## 2. Observation suitability (`sar_suitability.py`, `atlas-sar-suitability/1`)

Per 2 km block: reliable fraction (SNR >= 0 dB from NESZ) and the background damping margin,
10 log10((B - N) / N). Oil damps C-band VV by about 3-10 dB in reported cases, so margins of
6 dB (SUITABLE) and 3 dB (LIMITED, below INSUFFICIENT) are ATLAS reference values, reported with
+-1 dB sensitivity. Wind (ERA5) and incidence are context only; low wind never rejects anything.
Without NESZ the result is NOT_ASSESSED.

| Scene | Class | Blocks insufficient / limited / suitable | Margin p10/50/90 dB | +-1 dB suitable share | Wind |
|---|---|---|---|---|---|
| MC20 2023-09-24 | LIMITED | 47 / 52 / 1% | 0.2 / 3.4 / 4.7 | 7% / 0% | 3.5 m/s |
| Florida 2024-08-16 | SUITABLE (marginal) | 0 / 48 / 52% | 4.2 / 6.0 / 7.1 | 82% / 12% | 4.6 m/s |
| High Island 2023-07-12 | SUITABLE | 2 / 1 / 97% | | | 5.9 m/s |

## 3. Detector (`sar_physics.py`, `atlas-sar/physics-1`)

Extraction on noise-retained VV: 3x3 linear-power smoothing; robust background from block medians
at 1 and 3 km with MAD spread; seeds where contrast >= 4 dB and score >= 2 (seeds only on reliable
pixels when NESZ exists); hysteresis growth to 1.5 dB; shared candidate steps. An oriented line
filter for weak streaks is implemented but OFF: it lowered the development score in every setting.
Quality assessment is separate: reliable fraction, noise-floor fraction, contrast on reliable
pixels, footprint-edge fraction, elongation, texture, wind context; tier SUPPORTED / WEAK /
UNSUPPORTED (heuristic, not a probability; no candidate is removed).

Selection (development only, `selection.json`): seed 4 dB, no line filter; score 0.367 against
0.345 for classical x1 (VV validity) on the same data.

## 4. Evaluation (all retrospective; previously inspected data)

Scored support: VV-valid labelled pixels, the same for every detector.

| | Garcia val IoU / R | Garcia test IoU / R | NGA held-out IoU / R | GulfOilSAR test look-alike FP |
|---|---|---|---|---|
| Classical (VV validity) | 0.24 / 0.24 | 0.40 / 0.40 | 0.33 / 0.34 | 3.4% |
| Classical x1 (VV validity) | 0.69 / 0.80 | 0.68 / 0.71 | 0.55 / 0.61 | 47.1% |
| physics-1, all candidates | 0.61 / 0.86 | 0.68 / 0.81 | 0.63 / 0.72 | 17.8% |
| physics-1, without UNSUPPORTED | 0.54 / 0.74 | 0.69 / 0.81 | 0.57 / 0.64 | 9.9% |
| physics-1, SUPPORTED only | 0.55 / 0.74 | 0.70 / 0.81 | 0.57 / 0.64 | 9.8% |

- Missed oil objects >= 0.25 km² (all candidates / without UNSUPPORTED; x1): Garcia val 1 / 9 of 59
  (x1 10), Garcia test 1 / 1 of 13 (x1 5), NGA 3 / 18 of 52 (x1 11).
- Rejection rate of candidates by tier, without UNSUPPORTED: Garcia val 16%, Garcia test 4%, NGA
  30%, GulfOilSAR test 50%.
- Abstention (scene suitability INSUFFICIENT): GulfOilSAR test 5 of 12 windows (42%), validation
  33%; no effect on the look-alike rate there. Garcia and NGA: NOT_ASSESSED (no NESZ), 0%.
- Reliable-pixel coverage (GulfOilSAR test): 45% of scored pixels.
- Runtime per Garcia tile: classical 0.10 s, x1 0.25 s, physics-1 0.15 s; per 2048 px window
  about 0.5 s plus quality.

Trade-off: dropping UNSUPPORTED candidates cuts GulfOilSAR look-alike false alarms from 17.8% to
9.9% (x1: 47.1%) and costs 12 points of Garcia validation recall (0.86 to 0.74; x1 0.80) and 8
points on NGA. The registered rule (look-alike rate at most half of x1's with at least 80% of x1's
Garcia recall) is met on the retrospective sets, so physics-1 is integrated as an optional
detector.

**Unmeasured:** how many genuine oil pixels the reliability tiers reject. No labelled oil comes
with a noise annotation (Garcia and NGA lack NESZ; the GulfOilSAR windows contain no oil
polygons). On Garcia and NGA, tiers use only contrast and edge criteria.

## 5. Real cases (screened, nothing accepted)

Criteria registered before any search (`real_case_screening.json`); three cases screened:
- Huntington Beach 2021-10-01 (pipeline): the documented S1A image exists (01:58 UTC); the
  candidate at the documented location is UNSUPPORTED (36% reliable, noise-limited). Not selected.
- Main Pass pipeline 2023-11-16: no Sentinel-1 within 12 h. Not selected.
- **High Island 536, 2023-07-12 00:18 UTC** (NOAA mystery sheen, three NESDIS reports): SUITABLE,
  ERA5 wind 5.9 m/s; a SUPPORTED 1.16 km² candidate 140 m from the documented location. Prepared
  as REAL case `373df3a1-b954-4ee3-89a1-1b470a2842f5` with SAR, forcing and three detections
  (`docs/evaluation/real_hi20230712/`). **AIS not loaded**: two daily archives (about 820 MB)
  exceed the 500 MB budget. No slick uploaded or accepted.
- MC20 and Florida stay documented difficult cases: MC20 is noise-floor limited; Florida gives one
  SUPPORTED 0.30 km² candidate 227 m from the NOAA position, much smaller than the reported
  5.9 NM streak.

**Limitation found on High Island:** the main dark slick body is so dark that it reaches the
noise floor, so its tier is UNSUPPORTED; only the thin tail is SUPPORTED. The tier treats "noise
floor inside, reliable sea around" (a strong but censored contrast) like a noise-limited low-wind
area. Not changed here (no tuning on an unlabelled scene). Next fix: treat such pixels as a
censored lower bound on contrast judged against reliable surroundings, then re-evaluate on
development data.

## Strongest supported method and stopping point

Detection work stops here. The best-supported configuration is **physics-1 with VV validity,
noise-retained input and NESZ**, keeping all candidates for review and using the tiers as
review priority, not as a filter. It matches classical x1 on Garcia, beats it on NGA-Spill, and
roughly halves look-alike false alarms on GulfOilSAR. Classical remains the default. Remaining
limits: no fresh validation, unmeasured oil loss from tiers, the censored-contrast flaw above,
no look-alike classification, and NESZ is only available for scenes fetched by the ATLAS adapter.
