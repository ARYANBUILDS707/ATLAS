# High Island 536, 2023-07-12 (REAL; investigation complete)

**Status: the owner reviewed and accepted the automatically detected observation, and the
investigation ran: run `c72cbe24-2688-44cf-b7de-a1088c2bbebd`, decision UNKNOWN_SOURCE ("the
available evidence does not identify a specific source").** 96 vessels assessed, 4 simulated as
sources, 1,000 particles with 100% survival over 12 h, 12 h retrospective future movement, evidence
integrity verified (18 files). The run used code `92480c0-dirty`. Nothing was accepted
automatically; the sections below record how the case was prepared.

Reports: the original 13-page report is inside the run's evidence package (API `/runs/{id}/report`);
`report_presentation_regenerated.pdf` is a separate 14-page copy with the new layout, built from
the same stored artifacts, stating its provenance.

| Item | Value |
|---|---|
| Documentation | NOAA IncidentNews 10632, "mystery sheen", three NESDIS reports, approx 28.0497 N, 94.438 W |
| Satellite | Sentinel-1A `S1A_IW_GRDH_1SDV_20230712T001833_20230712T001858_049383_05F03B`, 2023-07-12 00:18:45 UTC, noise-retained VV/VH window |
| AIS | MarineCadastre `AIS_2023_07_11.zip` (383,777,328 B, SHA-256 `8b95516f...`) and `AIS_2023_07_12.zip` (390,194,268 B, `c6c987a5...`); 19,756,684 rows scanned, **184,216 kept, 558 vessels**; box 96-93 W, 26.5-29.5 N; 2023-07-11 11:00 to 2023-07-12 01:00 UTC; rows unchanged, normalized; public domain |
| Wind / currents | ERA5 u10/v10 (CC BY 4.0) and CMEMS uo/vo, 2023-07-10 to 2023-07-12, normalized |
| Observation | slick `f4b6ffdf-b4c6-424c-8445-3cd83103f881`, **accepted by the owner** (pending when prepared): physics-1 detection `0305f193` candidate #2, 1.17 km², perimeter 21.9 km, axis ratio 2.71, centroid 28.047 N, 94.423 W, 0.15 km from the documented location |
| Environmental preflight | **passed** on the pending slick: window 2023-07-11 12:18:45 to 2023-07-12 00:18:45 UTC; max current 0.93 m/s; max wind 9.8 m/s; drift up to 75.6 km plus 89.6 km buffer; required domain 95.35-93.50 W, 27.23-28.86 N inside the forcing (96-93 W, 26.5-29.5 N) and the AIS box; no land in domain |
| Readiness | all ready after the owner's acceptance |

## Why the main dark body is noise-limited and the tail is not

Measured on the noise-retained VV with the annotated noise (NESZ):

| Candidate | VV (with noise) | NESZ | Noise-corrected SNR | Surrounding sea above noise | reliable / SNR<0 / noise floor |
|---|---|---|---|---|---|
| Main body, 7.16 km² | -22.4 dB | -25.3 dB | -0.3 dB | 5.3 dB | 46% / 43% / 12% |
| Thin tail, 1.16 km² | -20.9 dB | -25.2 dB | +2.3 dB | 6.7 dB | 70% / 26% / 5% |

The sea around the body is only about 5 dB above the instrument noise. Strong damping by a slick
pushes the body's backscatter to the noise level, so the radar records mostly noise there: the
damping is real but censored (at least about 5 dB, value unknown), and noise-floor pixels are not
used as positive evidence. The tail lies where the sea is brighter (6.7 dB above noise) and is
damped less, so its contrast is actually measured. No threshold was lowered; the body stays a
separate automatic candidate (detection `0305f193` #1, 7.29 km²; classical x1 found it too).

The tail was chosen as the observation because it is the candidate with reliable measurement
support (noise-aware tier SUPPORTED, IoU 0.99 with the stored detection) next to the documented
location; classical x1 detects it independently (IoU 0.70). It is the edge of a larger feature:
investigating it alone treats a partial slick, which the owner should weigh at review.

## Case title

The case title was corrected from "candidate unreviewed" to "automatically detected partial slick,
accepted by the owner for investigation" through the audited title endpoint; the audit log keeps
both titles. The run's stored report keeps the title it had at run time.

Screenshots: `docs/screenshots/hi-01-overview.png`, `hi-02-detection.png`,
`hi-03-observation-pending.png`, `hi-04-supporting-data-ready.png`.

Licences: contains modified Copernicus Sentinel data 2023; ERA5 CC BY 4.0; Copernicus Marine
Service; MarineCadastre AIS public domain.
