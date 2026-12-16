# ATLAS product interface guide

ATLAS has two modes. Both use the same backend, data and results; nothing is computed in the
browser.

| Mode | Address | For |
|---|---|---|
| **Operator** (default) | `/`, `/detection`, `/investigation`, `/reports` | Detecting a possible spill, reviewing it, running an investigation, reading results, downloading reports |
| **Research** (advanced) | `/research` (button "Research mode" in the header; the old `/investigations` address redirects here) | Every scientific control, in six sections (D131): Data Sources, Detection & Verification, Historical Reconstruction, Vessel Analysis, Drift Simulation, Scientific Evaluation |

The header is one compact row: wordmark, navigation, a persistent status chip and two health dots.
The chip reads "Research prototype — validation incomplete" in operator mode and "Attribution FAILED
· Detection PARTIAL · MVP NOT MET" in research mode; **Details** opens a dialog with all three
findings, the failed criteria and the known limitations. These are scientific evaluation results,
not software errors. Health dots show text only when something is wrong.

## Pages (operator mode)

**Overview.** A light map of stored observations (teal: real satellite observations; violet:
synthetic demos), a recent-investigations list with real status (no observation, image loaded,
awaiting review, ready, running, investigated), and the selected investigation's result. "New
investigation" separates three routes: open a prepared investigation; upload a new observation
(Research mode); acquire external data (command-line adapters in `scripts/`; not automated from
the app). There is no live monitoring and no alert.

**Detection.**
1. Choose a satellite observation (only investigations with a stored image are listed).
2. The image loads and the map zooms to it.
3. "Detect possible oil spills" runs the evaluated default detector (classical). Rule: the default
   is used unless the operator chooses another integrated detector under *Advanced*; experimental
   detectors are labelled as such.
4. Each region is described in words: size, how much darker than the sea, and why it may still be
   a look-alike. "Zoom to region" and "Send for review".
5. Review: accept or reject with a note. Accepting means "worth investigating", not "confirmed oil".
   ATLAS never accepts on its own.

**Investigation.** Readiness is checked automatically: observation accepted; wind and current data;
vessel (AIS) reports; and coverage of the drift area (the environmental preflight runs on its own
once the observation is accepted). "Run investigation" is enabled only when all four pass; while
it runs, the real job stages are shown (tracing origin, checking vessel tracks, testing possible
sources, future movement, report). Results have four tabs:
- *Possible origin*: map with playback backwards in time, labelled "x h before the observation".
- *Vessel evidence*: the vessels simulated as possible sources, with track compatibility (0-1, not
  a probability) and how much a simulated release overlapped the slick; "Why this vessel was
  considered" (closest approach and time, recorded positions, gaps, speed); all assessed vessels
  on request. No vessel is labelled responsible.
- *Possible movement*: drift under the supplied forcing for the simulated hours; labelled as a
  retrospective simulation, not a validated forecast.
- *Summary*: plain decision, what ATLAS did, how certain it is, key facts, report downloads.

**Reports.** One card per completed investigation: plain result, view investigation, PDF report,
evidence package, "Check evidence integrity" (re-hashes every stored file), and data provenance
(inputs, hashes, method, code version, validation status).

## Plain-language mapping

| Technical (research mode, reports appendix) | Operator wording |
|---|---|
| UNKNOWN_SOURCE | The available evidence does not identify a specific source. |
| AMBIGUOUS | Several vessels have similar evidence. |
| SUPPORTED_LEADS | One vessel stands out as an unverified lead. |
| BLOCKED / insufficient coverage | More wind and ocean-current data is needed before this investigation can run. |
| R0 (0.75 L + 0.25 S) | Track compatibility (0-1) |
| F (median IoU) | Simulated release overlapped the slick by x% |
| Ensemble 50% / 90% mass regions | Solid / dashed possible origin outline |
| Conditional forward drift | Possible future movement |
| Environmental preflight | Data covers the drift area and time |

Not shown in operator mode: R0, F, R, L, S, random seed, ensemble configuration, native cadence,
eligibility gates, methodology identifiers (only under "Technical identifiers").

## High Island walk-through (real data, run `c72cbe24`)

Overview, select High Island -> Detection: the stored image, the default detector's regions and
the accepted observation (a 1.17 km² automatically detected partial slick) -> Investigation: all
checks green, investigation complete -> Summary: "The available evidence does not identify a
specific source", 96 vessels assessed, 4 simulated -> Possible origin, Vessel evidence, Possible
movement (12 h) -> Reports: integrity verified (18 files). All values are loaded from the API.

## Limits of the interface

- Creating investigations and uploading data happen in Research mode.
- Automatic acquisition of new satellite, AIS and forcing data from the app is not built: the
  adapters exist as scripts and need a job and UI wrapper (and credentials handling for ERA5 and
  Copernicus Marine).
- Observation quality is only assessed when the image carries radar noise information; ordinary
  uploads show "not assessed".
- Scientific status is unchanged: detection PARTIAL, attribution FAILED, MVP NOT MET.

Screenshots: `docs/screenshots/product-*.png`.

## Typography and design tokens

Inter (interface, body, tabular figures) and Manrope (wordmark, headings) are bundled as local
variable fonts in `frontend/src/fonts` (SIL OFL licences included); system fonts are the fallback
and no font service is contacted. Tokens live in `frontend/src/app/globals.css` (`--font-sans`,
`--font-display`, text sizes). Colour: deep navy header (#0b1f3a), light slate content surfaces,
navy primary buttons, teal/sky accents for geography; amber for the research status.

## Error and missing-data wording

Operator pages never show raw exception text: a failed request shows a plain sentence (for example
"More wind and ocean-current data is needed before this investigation can run.") with a folded
"Technical detail". Missing data is explained next to the next available action.

## Reports

Each completed investigation offers Download PDF, Download evidence and Check integrity. If a
regenerated presentation report exists beside the run (`scripts/regenerate_report.py --publish`),
it is offered separately and labelled; the run's own report and evidence package are unchanged.

Screenshots: `docs/screenshots/release-*.png`.

## Research mode (D131, D132)

- Same design system as operator mode. Visuals first: roughly three quarters of each result view is image, map or chart; metadata, equations and configuration are in drawers ("Data management", "Technical details") and collapsed sections.
- Left sidebar: investigation picker and case creation, run picker, the six sections with done/next state, and a "Next step" hint. The case and section are kept in the address (`?case=…&section=…`). "About this section" holds the short what/input/output description.
- Data Sources: four cards drawn from the stored files (radar image, AIS tracks, ERA5 wind and Copernicus Marine current arrows with a time slider).
- Detection: two synchronised maps (original and overlay), opacity slider, region bars, detector pipelines labelled by type; the detector behind the accepted observation is shown. Rejected research models are not shown.
- Reconstruction, vessels and drift share one map with a section legend; wind, current and particle layers are fetched on demand.
- Evaluation: grouped bar charts per dataset, never combined across protocols; engineering tests are shown apart from scientific accuracy.
- Conceptual diagrams are labelled "Illustration only, not data".
- Display-only API (D132): `GET /cases/{id}/assets/{asset}/vectors`, `.../tracks`, `GET /cases/{id}/detections`, `GET /runs/{id}/particles/{time}`; bounded subsamples of stored, hash-verified files. `GET /evaluation/summary` serves recorded results from `docs/evaluation/`.
- Screenshots: `docs/screenshots/research-0*.png`.
