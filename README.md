# ATLAS

**Maritime oil-spill detection and source investigation from satellite radar**

ATLAS is a research prototype that helps an analyst answer two questions about a possible oil
spill at sea: *is there a slick in this satellite image?* and *which recorded vessels, if any,
could plausibly have released it?* It combines satellite radar imagery, wind and ocean-current
data, and ship position reports into a single, reviewable investigation with a downloadable,
tamper-evident evidence package.

> **Status: research prototype, not a validated operational system.**
> Detection validation: **PARTIAL**. Source attribution validation: **FAILED**.
> Scientific MVP acceptance: **NOT MET**. ATLAS produces leads for expert review, never proof
> that a vessel is responsible. Its scores are compatibility indices, not probabilities.

![ATLAS overview page with the High Island investigation selected](docs/screenshots/release-01-overview.png)

## Contents

- [The problem](#the-problem)
- [The approach](#the-approach)
- [How an investigation works](#how-an-investigation-works)
- [Architecture](#architecture)
- [The application](#the-application)
- [Real case: High Island 536, Gulf of Mexico](#real-case-high-island-536-gulf-of-mexico)
- [Detection methods](#detection-methods)
- [Data sources](#data-sources)
- [Technology](#technology)
- [Installation](#installation)
- [Testing](#testing)
- [Scientific status and limitations](#scientific-status-and-limitations)
- [Documentation](#documentation)

## The problem

Oil released at sea, whether from an accident or from a ship illegally discharging oily waste,
spreads into a thin film on the water. These slicks are often found only after the fact, and the
responsible vessel has long since moved on.

Two kinds of evidence exist, but they are hard to connect:

- **Satellite radar** (synthetic aperture radar, SAR) can see slicks day or night and through
  cloud. Radar measures how rough the sea surface is; oil smooths the small waves, so a slick
  appears as a dark patch. Many other things also look dark: calm water in low wind, natural films
  from plankton, rain cells. These are called *look-alikes*.
- **Ship tracking** (the Automatic Identification System, AIS) records where many vessels were and
  when. But a slick is seen hours after release, after wind and currents have moved it, so simply
  asking "which ship is nearest the slick now?" usually points to the wrong vessel.

An investigator therefore has to reason backwards in time through ocean physics, then compare
that reconstruction with vessel tracks, while being honest about everything that is uncertain.

## The approach

ATLAS turns that reasoning into a repeatable, auditable workflow:

1. **Detect** dark, oil-like regions in a Sentinel-1 radar image, and check whether the image is
   good enough to show oil at all.
2. **Review**: a person must accept a region as worth investigating. ATLAS never accepts on its
   own, because look-alikes are common.
3. **Check the inputs**: confirm that wind, current and vessel data cover the time and area the
   slick could have travelled through. If they do not, the investigation is blocked rather than
   guessed.
4. **Trace back**: simulate many particles drifting *backwards* in time under the recorded wind
   and currents, with several slightly different model settings, to map where the oil could have
   been earlier.
5. **Match vessels**: find vessels whose recorded tracks passed through those possible origin
   areas at plausible times.
6. **Test forwards**: for each shortlisted vessel, simulate a release from its track and compare
   the result with the observed slick.
7. **Decide cautiously**: rank vessels by evidence compatibility and choose one of four outcomes:
   a supported lead for review, ambiguous, unknown source, or blocked. ATLAS is designed to
   abstain when evidence is weak.
8. **Report**: show possible future drift where data allow, and export a PDF report and an evidence
   package whose files are protected by SHA-256 hashes.

## How an investigation works

```mermaid
flowchart LR
    A[Sentinel-1 radar image] --> B[Automatic detection<br/>dark oil-like regions]
    B --> C{Analyst review}
    C -- rejected --> X[Stop: nothing investigated]
    C -- accepted --> D[Input check<br/>wind, currents, AIS coverage]
    W[ERA5 wind<br/>Copernicus Marine currents] --> D
    V[AIS vessel positions] --> D
    D -- not covered --> Y[BLOCKED]
    D -- covered --> E[Backward drift ensemble<br/>possible origin areas]
    E --> F[Vessel matching<br/>tracks through origin areas]
    F --> G[Forward release tests<br/>per shortlisted vessel]
    G --> H[Ranking, sensitivity checks<br/>and abstention rules]
    H --> I[Decision: supported lead,<br/>ambiguous, unknown source]
    I --> J[PDF report and<br/>hashed evidence package]
```

Every stage stores its output with a hash, and later stages read only verified files. The same
inputs and random seed reproduce the same result.

## Architecture

```mermaid
flowchart TB
    subgraph Browser
        UI[Next.js interface<br/>operator mode and research mode<br/>MapLibre maps]
    end
    subgraph Backend["Backend (FastAPI)"]
        API[REST API /api/v1]
        JOBS[Background job workers]
        REP[Report and evidence packaging]
    end
    subgraph Science["science/ (atlas_science)"]
        DET[SAR detection and<br/>observation quality]
        TR[Drift model, backtracking,<br/>AIS matching, ranking]
    end
    DB[(PostgreSQL + PostGIS<br/>Docker)]
    FS[(Artifact store<br/>hashed files)]
    EVAL[evaluation/<br/>synthetic truth and scoring]

    UI -- HTTP --> API
    API --> DB
    API --> JOBS
    JOBS --> DET
    JOBS --> TR
    JOBS --> REP
    JOBS --> FS
    REP --> FS
    EVAL -. scores stored predictions only .-> API
```

Design rules that the code enforces:

- `science/` is plain Python with no web, database or interface code, so the scientific engine can
  be tested on its own.
- Scientific computation runs in background jobs, never inside an HTTP request.
- `evaluation/` holds the ground truth for synthetic test cases and shares no solver code with
  `science/`; the API and jobs never read it.

| Path | Contents |
|---|---|
| `frontend/` | Next.js interface |
| `backend/` | FastAPI service, database models and migrations, jobs, reports |
| `science/` | Scientific engine (`atlas_science`) |
| `evaluation/` | Synthetic case generator, ground truth, baselines and scoring |
| `scripts/` | Data acquisition, case preparation and evaluation utilities |
| `data/fixtures/` | Small version-controlled test fixtures |
| `docs/` | Specification, decisions, progress, evaluations and screenshots |
| `research/` | Exploratory studies that are not part of the application |
| `artifacts/`, `models/`, `data/raw/` | Local outputs, model weights and datasets (not committed) |

## The application

ATLAS has two modes. **Operator mode** presents an investigation in plain language on four pages:
Overview, Detection, Investigation and Reports. **Research mode** (`/research`) exposes every
scientific control, score and intermediate result. All screenshots below are of the running
application with the real High Island case.

### Detection

The radar image is shown on a map. ATLAS marks dark, oil-like regions and describes each one in
words; the analyst can switch between the original image and the detected regions, and must review
a region before anything is investigated.

![Detection page with the High Island radar image and a detected region](docs/screenshots/release-02-detection.png)

### Possible origin

The slick is traced backwards in time. The shaded areas show where the oil could have been at
earlier times under the recorded wind and currents; grey lines are recorded vessel tracks. A
playback control steps back through time.

![Possible origin view with the backward drift areas and vessel tracks](docs/screenshots/release-03-origin.png)

### Vessel evidence

Vessels whose tracks passed the possible origin are listed with what was found: whether they
matched the origin area in time, whether a simulated release from their track resembles the slick,
and how close they came. No vessel is labelled responsible.

![Vessel evidence table for the High Island investigation](docs/screenshots/release-04-vessels.png)

### Possible future movement

Where the wind and current data extend beyond the observation, ATLAS simulates where the slick
could drift next. This is a retrospective model simulation, not a validated forecast, and ATLAS
does not extrapolate missing data.

![Possible future movement of the slick over 12 hours](docs/screenshots/release-05-movement.png)

### Summary and reports

The summary states the outcome in plain language, what ATLAS did, and how certain the result is.
The Reports page offers the PDF report, the evidence package and an integrity check that re-hashes
every stored file.

![Investigation summary](docs/screenshots/release-06-summary.png)

![Reports page with download and integrity check](docs/screenshots/release-07-reports.png)

### Research mode: a visual scientific workspace

Research mode keeps every technical control, organised into six sections that follow the method.
Each section leads with the actual data (images, maps, charts); explanations and metadata sit in
drawers and expandable details. The selected investigation and run stay the same across sections.

| Section | What you see |
|---|---|
| 1. Data Sources | Four cards of the loaded data: the radar image, recorded vessel tracks, and wind and ocean-current arrows with a time slider. Uploads, hashes and licences are in a Data Management drawer |
| 2. Detection & Verification | The original radar image beside the detection overlay, moving together; four detector cards with pipeline diagrams; region areas and the detector behind the accepted observation |
| 3. Historical Reconstruction | A large map with simulated particles, possible-origin density, mass regions and optional wind and current arrows, with playback |
| 4. Vessel Analysis | Vessel tracks on the map, a ranking bar chart, three compatibility bars for the selected vessel and the point and moving simulated slicks drawn against the observed one |
| 5. Drift Simulation | Possible future movement on a map with a timeline and an area-over-time chart |
| 6. Scientific Evaluation | Bar charts per dataset (IoU, precision, recall, Dice), look-alike false alarms, supported-lead counts, ranking against baselines and the actual failure cases |

![Research mode: data sources](docs/screenshots/research-01-data-sources.png)

![Research mode: detection model lab](docs/screenshots/research-02-detection.png)

![Research mode: historical reconstruction with wind, currents and particles](docs/screenshots/research-03-reconstruction.png)

![Research mode: vessel analysis](docs/screenshots/research-04b-final-ranking.png)

![Research mode: scientific evaluation](docs/screenshots/research-06-scientific-evaluation.png)

The validation status is always one click away from the header.

![Validation status details](docs/screenshots/release-09-validation-details.png)

## Real case: High Island 536, Gulf of Mexico

On 12 July 2023, NOAA reported a "mystery sheen" in the High Island 536 area off Texas
(IncidentNews 10632). ATLAS investigated the Sentinel-1A image from 2023-07-12 00:18 UTC using
real data throughout.

![Real Sentinel-1 radar image of High Island 536 with the detected candidates](docs/evaluation/sar_physics/real_hi20230712/hi20230712_physics.png)

*Left: the real Sentinel-1 VV radar image; the dark feature is the reported sheen and the cross
marks the documented location. Middle: observation quality across the scene. Right: candidate
regions found by the noise-aware detector.*

The main dark body is so strongly damped that its radar signal falls to the instrument's noise
level, so ATLAS does not treat those pixels as reliable evidence. The analyst therefore accepted
the thinner tail, whose contrast is actually measured, as a **partial slick**: a possible slick,
not confirmed oil.

| Item | Result |
|---|---|
| Satellite image | Sentinel-1A IW GRD, 2023-07-12 00:18:45 UTC |
| Observation | automatically detected partial slick, 1.17 km², accepted by the analyst |
| Wind and currents | ERA5 and Copernicus Marine, real |
| Vessel data | 184,213 AIS position reports from 558 vessels (NOAA MarineCadastre) |
| Backtracking | 12 hours, 1,000 particles, 100% survival |
| Vessels | 96 assessed, 4 simulated as possible sources |
| Future movement | 12 hours, retrospective simulation |
| Decision | **UNKNOWN_SOURCE**: the available evidence does not identify a specific source |
| Evidence | 18 files, integrity verified |

This is a cautious result: no vessel matched both the possible origin and the observed slick well
enough to be singled out. The source may be a vessel without AIS, another vessel, or not a vessel
at all. Full record: [docs/evaluation/real_hi20230712/README.md](docs/evaluation/real_hi20230712/README.md).

### Why look-alikes matter

Not every dark patch is oil. This real Sentinel-1 scene over the MC20 site in the Gulf of Mexico
was taken in low wind: large areas are dark because the sea is calm, and much of the image sits at
the radar's noise floor. This is why ATLAS requires a human review and assesses observation
quality before investigating.

<img src="docs/evaluation/sar_real_mc20/original_vv.png" alt="Real Sentinel-1 VV image of the MC20 site in low wind with many dark look-alike areas" width="480">

## Detection methods

Four detectors are integrated. The classical detector is the default; the others are experimental
and offered under an advanced option.

| Detector | Method | Status |
|---|---|---|
| `atlas-sar/dark-region-1` | Classical: regions clearly darker than the local sea | Default; evaluated, PARTIAL |
| `atlas-sar/dark-region-x1` | Classical, multi-scale with hysteresis | Experimental |
| `atlas-sar/physics-1` | Classical and noise-aware, with reliability tiers per region | Experimental, retrospective evaluation only |
| TideTrace U-Net++ (`@1e69cb7`) | Pretrained neural network, MIT licence | Experimental; produces false regions near image edges |

Retrospective results on public labelled datasets (no threshold was tuned on test data):

| | Garcia-INPE test IoU | NGA-Spill held-out IoU | GulfOilSAR look-alike false positives |
|---|---|---|---|
| Classical x1 | 0.68 | 0.55 | 47.1% |
| physics-1, all candidates | 0.68 | 0.63 | 17.8% |
| physics-1, without unsupported regions | 0.69 | 0.57 | 9.9% |

IoU (intersection over union) measures how well detected and labelled oil overlap; 1.0 is perfect.
These figures come from labelled tiles that contain oil, so they do not measure false alarms on
clean sea. Details: [docs/evaluation/sar_physics/README.md](docs/evaluation/sar_physics/README.md)
and [docs/evaluation/sar_nga_spill.md](docs/evaluation/sar_nga_spill.md).

Other models were studied but are not in the application, either because they failed the
pre-registered integration test or because their weights have no licence (see
[docs/DECISIONS.md](docs/DECISIONS.md), D123 and D124).

## Data sources

| Data | Source | Licence |
|---|---|---|
| Radar imagery | Copernicus Sentinel-1 IW GRD, via Microsoft Planetary Computer | Copernicus open data |
| Vessel positions | NOAA MarineCadastre AIS daily archives (US waters) | Public domain |
| Wind | ECMWF ERA5 hourly 10 m wind | CC BY 4.0 |
| Ocean currents | Copernicus Marine `GLOBAL_ANALYSISFORECAST_PHY_001_024` | Copernicus Marine licence |
| Detection benchmarks | Garcia-INPE, NGA-Spill, GulfOilSAR | CC BY 4.0 |
| Synthetic cases | Generated by `evaluation/` with known ground truth | Synthetic |

Every case is labelled as real, synthetic or mixed. Raw provider downloads are not stored in Git;
the scripts in `scripts/` (for example `fetch_sentinel1_grd_window.py`,
`fetch_marinecadastre_ais.py` and `fetch_matched_forcing.py`) acquire and normalise them. Fetching
data from inside the application is not built yet.

## Technology

| Layer | Technology |
|---|---|
| Interface | Next.js 16, React 19, TypeScript, Tailwind CSS 4, MapLibre GL 5; Inter and Manrope fonts bundled locally (SIL OFL) |
| API | Python 3.12, FastAPI, SQLAlchemy, Alembic, GeoAlchemy2 |
| Database | PostgreSQL 17 with PostGIS 3.6 in Docker |
| Science | NumPy, SciPy, xarray, netCDF4, rasterio, Shapely, pyproj; PyTorch for the pretrained detector |
| Reports | ReportLab and Matplotlib |
| Tooling | `uv` for Python, `pnpm` for Node, pytest, Playwright, ESLint |

## Installation

Tested on macOS (Apple silicon). You need Docker, [`uv`](https://docs.astral.sh/uv/) (it installs
Python 3.12 automatically), Node.js 24 or later, and `pnpm` 10. Ports used, all on localhost:
interface 3000, API 8001, database 5435.

### 1. Configure

```sh
git clone https://github.com/ARYANBUILDS707/ATLAS.git
cd ATLAS
cp .env.example .env                        # then set POSTGRES_PASSWORD
cp frontend/.env.example frontend/.env.local
```

The database password is applied when the database volume is first created; changing `.env`
later does not change it.

### 2. Install dependencies

```sh
(cd backend && uv sync --locked)            # also installs the science package, including PyTorch
(cd frontend && pnpm install --frozen-lockfile)
```

Optional, only for the pretrained detector: download the pinned model weights. The file is
verified by SHA-256 and stored in the Git-ignored `models/` directory.

```sh
(cd science && uv sync --locked --extra ml && uv run python ../scripts/fetch_sar_model.py)
```

### 3. Start

```sh
docker compose up -d --wait                 # PostgreSQL + PostGIS
(cd backend && uv run alembic upgrade head) # create or update the database schema
(cd backend && uv run python -m atlas_api)  # API on http://127.0.0.1:8001 (keeps running)
(cd frontend && pnpm dev)                   # interface on http://localhost:3000, in a second terminal
```

Open http://localhost:3000. Research mode is at http://localhost:3000/research and the API
documentation at http://127.0.0.1:8001/docs.

A fresh database is empty. To try the full workflow, create a synthetic case in research mode and
upload the files from a fixture such as `data/fixtures/dev/3b6da7f53ef1`, or run the scripted demo
against the running API:

```sh
python3 scripts/demo_investigation.py data/fixtures/dev/3b6da7f53ef1
```

Real cases are prepared with the scripts in `scripts/` (for example `create_real_hi_case.py`).
They download provider data, some of it large.

### Stop

Press Ctrl+C in the API and interface terminals, then:

```sh
docker compose down    # keeps the data; adding -v permanently deletes the database volume
```

## Testing

```sh
(cd science && uv run --extra ml pytest)              # scientific engine, no database
(cd backend && uv run pytest)                         # API and jobs; needs the database
(cd evaluation && uv sync --locked && uv run pytest)  # synthetic generator and scoring
(cd evaluation && uv run python -m atlas_evaluation.verify)   # frozen fixtures unchanged
(cd frontend && pnpm typecheck && pnpm lint)
(cd frontend && pnpm exec playwright install chromium && pnpm test:e2e)   # browser tests
```

Latest recorded results: science 453 passed, backend 373 passed, evaluation 42 passed, browser
tests 16 passed and 1 skipped (a database-outage test that runs only when requested). The browser
tests build the production interface and use their own ports (3100, 8101) and database
(`atlas_e2e`).

## Scientific status and limitations

ATLAS was tested against its own pre-registered acceptance criteria and did not pass them. The
results are reported as they are.

- **Attribution validation FAILED.** On 16 held-out synthetic cases with known sources, ATLAS gave
  3 false supported leads, and 1 correct supported lead in the 9 cases where the source could be
  identified. Its ranking was barely different from a simpler peak-matching baseline.
  See [docs/evaluation/RESULTS.md](docs/evaluation/RESULTS.md).
- **Detection validation PARTIAL.** Measured only on labelled tiles; false alarms on look-alikes
  remain substantial, and false alarms on clean sea were not measured.
- **Difficult scenes.** In low wind much of the image is at the radar noise floor; narrow, faint
  streaks can be missed.
- **Forward testing is not independent.** It uses the same drift model as the backtracking, so
  agreement shows consistency, not independent verification.
- **Future movement is not a forecast.** It is a retrospective simulation without weathering and
  is never extrapolated beyond the available data.
- **Non-vessel sources** such as platforms, pipelines and natural seeps are outside the vessel
  model; ATLAS can only report that no vessel stands out.
- **Evidence hashes** show that files are unchanged since they were created; they do not establish
  legal admissibility.

Making ATLAS operational would require labelled real incidents with known sources, independent
validation of the drift model, look-alike classification and legal review.

## Documentation

| Document | Purpose |
|---|---|
| [V3 specification](docs/ATLAS_V3_SPECIFICATION.pdf) | Scientific source of truth |
| [Implementation amendment](docs/IMPLEMENTATION_AMENDMENT.md) | Approved differences from the specification |
| [Architecture](docs/ARCHITECTURE.md) | System design |
| [Development plan](docs/DEVELOPMENT_PLAN.md) | Module scope and acceptance criteria |
| [Decisions](docs/DECISIONS.md) | Recorded decisions D1 to D133 |
| [Progress](docs/PROGRESS.md) | Current state with evidence |
| [Evaluation results](docs/evaluation/RESULTS.md) | Attribution evaluation on synthetic cases |
| [Presentation handover](docs/FINAL_PRESENTATION_HANDOVER.md) | Walkthrough, demo cases and common questions |
| [Interface guide](docs/PRODUCT_INTERFACE_GUIDE.md) | Operator and research mode design |
| [Real data integration](docs/REAL_DATA_INTEGRATION.md) | Provider data and normalisation |
| [Evaluation package](evaluation/README.md) | Synthetic generator equations and rules |
| [Fonts and licences](frontend/src/fonts/README.md) | Bundled font sources |

## Licence and attribution

No licence has been chosen yet for the ATLAS source code. Third-party data and model licences are
listed above. Contains modified Copernicus Sentinel data (2021 to 2024) and Copernicus Marine
Service information. ERA5 data are from the Copernicus Climate Change Service.
