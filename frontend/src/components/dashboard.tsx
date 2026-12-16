"use client";

import type { Feature, FeatureCollection, Geometry } from "geojson";
import { useCallback, useEffect, useMemo, useState } from "react";

import { hypothesisKey, VesselAnalysis } from "@/components/candidates-panel";
import { CasePanel } from "@/components/case-panel";
import { DecisionPanel } from "@/components/decision-panel";
import { type Annotation, AnnotationPanel, NO_ANNOTATION } from "@/components/annotation-panel";
import { DetectionPanel } from "@/components/detection-panel";
import { EvidencePanel } from "@/components/evidence-panel";
import { IntakePanel, ObservationPanel } from "@/components/intake-panel";
import { DataSourcesVisual } from "@/components/research/data-sources";
import { DetectionLab, observationOrigin } from "@/components/research/detection-lab";
import { Drawer, LayerChips, MetricRow, ParticleIllustration } from "@/components/research/viz";
import { arrowFeatures } from "@/lib/vectors";
import { type Drawing, type LayerData, MapView, type SarImage } from "@/components/map-view";
import { RunPanel } from "@/components/run-panel";
import { type ScienceConfig } from "@/components/research/config";
import { DriftBar, DriftPanels } from "@/components/research/drift";
import { ScientificEvaluation } from "@/components/research/evaluation";
import { RunConfiguration, TransportModel } from "@/components/research/reconstruction";
import { Timeline } from "@/components/timeline";
import { Block, Button, EmptyState, Problem } from "@/components/ui";
import {
  api, ApiError, type Asset, type Candidate, type CandidateDetail, type Case,
  type DecisionDetail, type Detection, type Forecast, type Forward, type Methodology, type Particles, type Run,
  type RunItem, type Sensitivity, type Slice, type SliceInfo, type Slick, type VectorField,
} from "@/lib/api";
import { DECISION_TITLES, utc } from "@/lib/format";

interface Results {
  run: Run;
  slices: SliceInfo[];
  tracks: FeatureCollection;
  candidates: Candidate[];
  forward: Forward;
  decision: DecisionDetail;
  sensitivity: Sensitivity;
  forecast: Forecast;
}

// The research workspace in six sections, in the order a presenter explains ATLAS.
const SECTIONS = [
  { key: "data", title: "Data Sources", sub: "Satellite, vessel, wind and current data",
    does: "Collects the four datasets an investigation needs and records each file's provenance and SHA-256 hash.",
    input: "Files from Copernicus Sentinel-1, NOAA MarineCadastre, ECMWF ERA5 and Copernicus Marine (GeoTIFF, CSV, NetCDF).",
    output: "Stored, hashed inputs with their coverage in time and space." },
  { key: "detection", title: "Detection & Verification", sub: "Find and review possible slicks",
    does: "Finds dark, oil-like regions in the radar image; an analyst accepts or rejects one as the observation to investigate.",
    input: "A calibrated Sentinel-1 radar image.",
    output: "Candidate regions with area and contrast, and one reviewed observation. Never confirmed oil." },
  { key: "reconstruction", title: "Historical Reconstruction", sub: "Trace the slick back in time",
    does: "Checks that wind and current data cover the drift area, then traces the slick backwards with an ensemble of particle simulations.",
    input: "The accepted observation, the wind and current file and the run configuration.",
    output: "Possible-origin density with inner (50%) and outer (90%) mass regions for every saved time." },
  { key: "vessels", title: "Vessel Analysis", sub: "Match, test and rank vessels",
    does: "Matches recorded vessel tracks to the possible origin, simulates releases from the best matches and ranks them cautiously.",
    input: "Origin densities, AIS vessel tracks and the observed slick.",
    output: "Compatibility scores, release tests and a decision: supported lead, ambiguous, unknown source or blocked." },
  { key: "drift", title: "Drift Simulation", sub: "Possible future movement",
    does: "Simulates where the observed slick could drift after the satellite image, when the wind and current data reach that far.",
    input: "The observed slick and the wind and current file.",
    output: "Simulated positions and mass regions for each hour: a retrospective simulation, not a forecast." },
  { key: "evaluation", title: "Scientific Evaluation", sub: "Accuracy, limits and evidence",
    does: "Shows how well the methods were measured to work, what failed, and the evidence for the selected run.",
    input: "Recorded evaluation results and the selected run's stored files.",
    output: "Accuracy tables, validation status, limitations, and report and evidence downloads." },
] as const;
type SectionKey = (typeof SECTIONS)[number]["key"];
const LEGEND: Partial<Record<SectionKey, string[]>> = {
  detection: ["slick", "candidates", "overlay", "sar", "annotation"],
  reconstruction: ["slick", "particles", "density", "region50", "region90", "wind", "current", "tracks", "positions"],
  vessels: ["slick", "density", "region50", "region90", "tracks", "reports", "positions", "footprint"],
  drift: ["slick", "forecast", "wind", "current"],
};
const MAP_TITLE: Partial<Record<SectionKey, string>> = {
  detection: "Satellite radar image",
  reconstruction: "Possible origin over time",
  vessels: "Vessel tracks and simulated releases",
  drift: "Possible future movement",
};

const collection = (features: (Feature | null | undefined)[]): FeatureCollection => ({
  type: "FeatureCollection",
  features: features.filter((f): f is Feature => !!f?.geometry),
});

// The analyst's polygon (or open line) plus numbered vertices that can be dragged.
function annotationLayer(annotation: Annotation): FeatureCollection {
  const { vertices, closed } = annotation;
  const features: Feature[] = vertices.map((point, index) => ({
    type: "Feature", properties: { index }, geometry: { type: "Point", coordinates: point },
  }));
  if (closed && vertices.length >= 3) {
    features.push({ type: "Feature", properties: {},
      geometry: { type: "Polygon", coordinates: [[...vertices, vertices[0]]] } });
  } else if (vertices.length >= 2) {
    features.push({ type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: vertices } });
  }
  return { type: "FeatureCollection", features };
}

/** Keep the case and section in the address so a reload or a shared link opens the same view. */
function remember(params: Record<string, string | null>) {
  const url = new URL(window.location.href);
  for (const [key, value] of Object.entries(params)) {
    if (value) url.searchParams.set(key, value);
    else url.searchParams.delete(key);
  }
  window.history.replaceState(null, "", url);
}

export function Dashboard() {
  const [cases, setCases] = useState<Case[]>([]);
  const [caseId, setCaseId] = useState<string | null>(null);
  const [section, setSection] = useState<SectionKey>("data");
  const [assets, setAssets] = useState<Asset[]>([]);
  const [slick, setSlick] = useState<Slick | null>(null);
  const [runs, setRuns] = useState<RunItem[]>([]);
  const [runId, setRunId] = useState<string | null>(null);
  const [loaded, setLoaded] = useState<Results | null>(null);
  const [chosenTime, setChosenTime] = useState<string | null>(null);
  const [loadedSlice, setLoadedSlice] = useState<{ run: string; slice: Slice } | null>(null);
  const [vessel, setVessel] = useState<string | null>(null);
  const [loadedDetail, setLoadedDetail] = useState<CandidateDetail | null>(null);
  const [hypothesis, setHypothesis] = useState<string | null>(null);
  const [methodology, setMethodology] = useState<Methodology | null>(null);
  const [refused, setRefused] = useState<ApiError | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [ranDetection, setRanDetection] = useState<Detection | null>(null);
  const [stored, setStored] = useState<{ case: string; items: Detection[] } | null>(null);
  const [annotating, setAnnotating] = useState(false);
  const [drawer, setDrawer] = useState<"data" | "technical" | null>(null);
  const [on, setOn] = useState({ wind: false, ocean: false, particles: true });
  const [vecs, setVecs] = useState<{ key: string; wind?: VectorField; current?: VectorField } | null>(null);
  const [cloud, setCloud] = useState<{ key: string; data: Particles } | null>(null);
  const [sarImage, setSarImage] = useState<SarImage | undefined>(undefined);
  const [annotation, setAnnotation] = useState<Annotation>(NO_ANNOTATION);
  const [forecastHour, setForecastHour] = useState<{ run: string; hours: number } | null>(null);
  const [pickedCandidate, setPickedCandidate] = useState<number | null>(null);
  const [visits, setVisits] = useState(0);

  const current = cases.find((c) => c.id === caseId) ?? null;
  const fail = useCallback((problem: unknown) => setError(problem as ApiError), []);

  useEffect(() => {
    api.cases().then((r) => {
      setCases(r.items);
      // Opened from Overview, Reports or a shared link: /research?case=<id>&section=<key>
      const params = new URLSearchParams(window.location.search);
      const wanted = params.get("case");
      if (wanted && r.items.some((c) => c.id === wanted)) setCaseId(wanted);
      const named = SECTIONS.find((s) => s.key === params.get("section"));
      if (named) setSection(named.key);
    }).catch(fail);
    api.methodology().then(setMethodology).catch(fail);
  }, [fail]);

  const reloadInputs = useCallback(() => {
    if (!caseId) return;
    Promise.all([api.assets(caseId), api.slicks(caseId)])
      .then(([a, s]) => {
        setAssets(a.items);
        setSlick(s.items.at(-1) ?? null); // the latest version
      })
      .catch(fail);
  }, [caseId, fail]);

  const reloadRuns = useCallback(() => {
    if (!caseId) return;
    api.runs(caseId).then((r) => {
      setRuns(r.items);
      setRunId((now) => now ?? r.items[0]?.run_id ?? null);
    }).catch(fail);
  }, [caseId, fail]);

  const selectCase = (id: string) => {
    setCaseId(id || null);
    remember({ case: id || null });
    setAnnotation(NO_ANNOTATION);
    setSarImage(undefined);
    setAssets([]);
    setSlick(null);
    setRuns([]);
    setRunId(null);
    setRefused(null);
    setError(null);
    setRanDetection(null);
    setStored(null);
    setPickedCandidate(null);
  };

  const go = (key: SectionKey) => {
    setSection(key);
    setVisits((n) => n + 1);
    remember({ section: key });
  };

  useEffect(() => {
    reloadInputs();
    reloadRuns();
  }, [reloadInputs, reloadRuns]);

  // Results exist only for a SUCCEEDED job. Everything shown is keyed by the run it came from, so
  // nothing from another run can appear while the next one loads.
  const succeeded = runs.find((r) => r.run_id === runId)?.job.state === "SUCCEEDED";
  useEffect(() => {
    let stale = false;
    if (!runId || !succeeded) return;
    Promise.all([
      api.run(runId), api.slices(runId), api.tracks(runId), api.candidates(runId),
      api.forward(runId), api.decision(runId), api.sensitivity(runId), api.forecast(runId),
    ])
      .then(([run, slices, tracks, candidates, forward, decision, sensitivity, forecast]) => {
        if (stale) return;
        setLoaded({
          run, slices: slices.items, tracks, candidates: candidates.items, forward, decision,
          sensitivity, forecast,
        });
        const leader = candidates.items.find((c) => c.selection === "SHORTLISTED") ?? candidates.items[0];
        setVessel(leader?.vessel_id ?? null);
        setChosenTime(leader?.peak_time ?? slices.items.at(-1)?.time ?? null);
        setHypothesis(null);
      })
      .catch((problem) => !stale && fail(problem));
    return () => {
      stale = true;
    };
  }, [runId, succeeded, fail]);

  const results = loaded && loaded.run.id === runId && succeeded ? loaded : null;
  const time = results ? chosenTime : null;

  useEffect(() => {
    let stale = false;
    if (!results || !time) return;
    api.slice(results.run.id, time)
      .then((next) => !stale && setLoadedSlice({ run: results.run.id, slice: next }))
      .catch((problem) => !stale && fail(problem));
    return () => {
      stale = true;
    };
  }, [results, time, fail]);

  const slice = results && loadedSlice?.run === results.run.id ? loadedSlice.slice : null;
  const candidate = results?.candidates.find((c) => c.vessel_id === vessel) ?? null;
  const runIdShown = results?.run.id;
  useEffect(() => {
    let stale = false;
    if (!runIdShown || !candidate) return;
    api.candidate(runIdShown, candidate.id)
      .then((next) => !stale && setLoadedDetail(next))
      .catch((problem) => !stale && fail(problem));
    return () => {
      stale = true;
    };
  }, [runIdShown, candidate, fail]);

  const detail = candidate && loadedDetail?.id === candidate.id ? loadedDetail : null;
  const selectVessel = useCallback((id: string) => {
    setVessel(id);
    setHypothesis(null);
    // The map jumps to the time and place where this vessel matched the possible origin best.
    const best = loaded?.candidates.find((c) => c.vessel_id === id)?.peak_time;
    if (best) setChosenTime(best);
  }, [loaded]);

  const hypotheses = useMemo(
    () => results?.forward.candidates.find((c) => c.vessel_id === vessel)?.hypotheses ?? [],
    [results, vessel],
  );
  const shown =
    hypotheses.find((h) => hypothesisKey(h) === hypothesis) ??
    hypotheses.find((h) => h.hypothesis.best) ?? null;

  // Future movement has its own timeline. It opens at the end of the simulation.
  const driftHour = results
    ? (forecastHour?.run === results.run.id ? forecastHour.hours : results.forecast.hours ?? 0)
    : 0;

  // Stored detections of this case: the one that produced the accepted observation is shown first.
  useEffect(() => {
    if (!caseId) return;
    let live = true;
    api.detections(caseId).then((items) => live && setStored({ case: caseId, items })).catch(() => live && setStored({ case: caseId, items: [] }));
    return () => { live = false; };
  }, [caseId, slick?.id, ranDetection?.detection_id]);
  const activeDetection = useMemo<Detection | null>(() => {
    if (ranDetection?.state === "SUCCEEDED") return ranDetection;
    const items = stored?.case === caseId ? stored.items : [];
    const origin = observationOrigin(slick);
    return items.find((d) => origin && d.detection_id.startsWith(origin.detection)) ?? items[0] ?? null;
  }, [ranDetection, stored, caseId, slick]);
  const candidateRegions = useMemo(() => activeDetection?.result?.candidates ?? [], [activeDetection]);

  // Wind, current and particle layers are fetched from the stored files only when switched on.
  const forcingAsset = assets.filter((a) => a.kind === "forcing_nc").at(-1) ?? null;
  const vecTime = section === "drift"
    ? (results?.forecast.slices.find((x) => x.hours_after === driftHour)?.time ?? current?.observation_time ?? null)
    : time;
  const vecKey = `${forcingAsset?.id}|${vecTime}|${on.wind}|${on.ocean}`;
  useEffect(() => {
    if (!(section === "reconstruction" || section === "drift") || !forcingAsset || !current || !(on.wind || on.ocean)) return;
    let live = true;
    Promise.all([
      on.wind ? api.vectors(current.id, forcingAsset.id, "wind", vecTime, 24) : Promise.resolve(undefined),
      on.ocean ? api.vectors(current.id, forcingAsset.id, "current", vecTime, 24) : Promise.resolve(undefined),
    ]).then(([wind, cur]) => live && setVecs({ key: vecKey, wind, current: cur })).catch(() => live && setVecs(null));
    return () => { live = false; };
  }, [section, forcingAsset, current, vecTime, vecKey, on]);
  const cloudKey = results && time ? `${results.run.id}|${time}` : null;
  useEffect(() => {
    if (section !== "reconstruction" || !on.particles || !results || !time) return;
    let live = true;
    api.particles(results.run.id, time).then((data) => live && setCloud({ key: `${results.run.id}|${time}`, data })).catch(() => live && setCloud(null));
    return () => { live = false; };
  }, [section, on.particles, results, time]);

  const layers = useMemo<LayerData>(() => {
    const box = current?.bounding_box;
    const marked = (feature: Feature): Feature => ({
      ...feature,
      properties: { ...feature.properties, selected: feature.properties?.vessel_id === vessel },
    });
    const tracks = results?.tracks.features ?? [];
    const base: LayerData = {
      domain: collection([box && {
        type: "Feature", properties: {},
        geometry: { type: "Polygon", coordinates: [[
          [box.min_lon, box.min_lat], [box.max_lon, box.min_lat], [box.max_lon, box.max_lat],
          [box.min_lon, box.max_lat], [box.min_lon, box.min_lat],
        ]] },
      }]),
      slick: collection([slick && { type: "Feature", properties: {}, geometry: slick.geometry }]),
    };
    const fresh = vecs?.key === vecKey ? vecs : null;
    const flow: LayerData = {
      wind: on.wind ? arrowFeatures(fresh?.wind ?? null) : undefined,
      current: on.ocean ? arrowFeatures(fresh?.current ?? null) : undefined,
    };
    if (section === "detection") {  // the manual-drawing map only; the model lab draws its own maps
      return {
        ...base,
        candidates: collection(candidateRegions.map((c) => ({
          type: "Feature", properties: { rank: c.rank, selected: c.rank === pickedCandidate }, geometry: c.geometry }))),
        sar: sarImage,
        annotation: annotationLayer(annotation),
      };
    }
    const positions = collection((slice?.vessels ?? []).map((v) => v.lon === null || v.lat === null ? null : marked({
      type: "Feature",
      properties: { vessel_id: v.vessel_id, status: v.status },
      geometry: { type: "Point", coordinates: [v.lon, v.lat] },
    })));
    const supported = collection(tracks.filter((f) => f.properties?.kind === "interpolation_supported").map(marked));
    if (section === "reconstruction") {
      const points = cloud && cloud.key === cloudKey && on.particles ? cloud.data.points : [];
      return {
        ...base, ...flow, density: slice?.density, regions: slice?.regions, tracks: supported, positions,
        particles: collection(points.map(([lon, lat]) => ({ type: "Feature", properties: {}, geometry: { type: "Point", coordinates: [lon, lat] } }))),
      };
    }
    if (section === "vessels") {
      return {
        ...base, density: slice?.density, regions: slice?.regions, tracks: supported, positions,
        reports: collection(tracks.filter((f) => f.properties?.kind === "observed").map(marked)),
        footprint: collection([shown?.footprint]),
      };
    }
    if (section === "drift") {
      return {
        ...base, ...flow,
        forecast: results ? collection(
          results.forecast.contours.features.filter((f) => f.properties?.hours_after === driftHour)) : undefined,
      };
    }
    return base;
  }, [current, slick, slice, results, vessel, shown, candidateRegions, driftHour, sarImage, annotation,
    pickedCandidate, section, vecs, vecKey, on, cloud, cloudKey]);

  const drawing = useMemo<Drawing>(() => ({
    active: annotation.drawing,
    onAdd: (point) => setAnnotation((a) => (a.drawing ? { ...a, vertices: [...a.vertices, point] } : a)),
    onMove: (index, point) => setAnnotation((a) => ({
      ...a, vertices: a.vertices.map((v, i) => (i === index ? point : v)),
    })),
  }), [annotation.drawing]);

  // On Drift the view fits the slick and every simulated hour; vessel selection jumps to its best match.
  const forecastFeatures = results?.forecast.contours.features;
  const slickGeometry = slick?.geometry;
  const imageFocus = useMemo(() => {
    const points: number[][] = [];
    const visit = (node: unknown) => {
      if (!Array.isArray(node)) return;
      if (typeof node[0] === "number") points.push(node as number[]);
      else node.forEach(visit);
    };
    if (section === "detection") sarImage?.coordinates.forEach((c) => points.push(c));
    else if (section === "drift" && forecastFeatures?.length) {
      for (const f of forecastFeatures) visit((f.geometry as { coordinates?: unknown }).coordinates);
      visit((slickGeometry as { coordinates?: unknown } | undefined)?.coordinates);
    }
    if (!points.length) return null;
    const lons = points.map((c) => c[0]), lats = points.map((c) => c[1]);
    return { key: `${caseId}-${slick?.id ?? ""}-${section}-${visits}`,
      box: [Math.min(...lons), Math.min(...lats), Math.max(...lons), Math.max(...lats)] as [number, number, number, number] };
  }, [section, sarImage, forecastFeatures, slickGeometry, caseId, slick?.id, visits]);

  const unavailable = slice?.vessels.find((v) => v.vessel_id === vessel && v.status === "UNAVAILABLE");
  const has = (kind: string) => assets.some((a) => a.kind === kind);
  const investigated = runs.some((r) => r.job.state === "SUCCEEDED");

  // Section state for the navigation: done, ready to look at, or waiting for an earlier step.
  const state: Record<SectionKey, "done" | "open" | "waiting"> = {
    data: has("ais_csv") && has("forcing_nc") && (has("sar_geotiff") || !!slick) ? "done" : current ? "open" : "waiting",
    detection: slick?.review_status === "accepted" ? "done" : has("sar_geotiff") || slick ? "open" : "waiting",
    reconstruction: investigated ? "done" : slick?.review_status === "accepted" ? "open" : "waiting",
    vessels: results ? "done" : "waiting",
    drift: results ? (results.forecast.status === "AVAILABLE" ? "done" : "open") : "waiting",
    evaluation: "open",
  };
  const NEXT: [boolean, string, SectionKey | null][] = [
    [!current, "Choose an investigation or create a new case.", null],
    [state.data !== "done", "Upload the satellite image, vessel reports and the wind and current file.", "data"],
    [state.detection !== "done", "Detect possible slicks, send one to review, then accept or reject it.", "detection"],
    [!investigated, "Check coverage and start the historical reconstruction.", "reconstruction"],
  ];
  const next = NEXT.find(([pending]) => pending);
  const meta = SECTIONS.find((s) => s.key === section)!;
  const config = ((results?.run.config ?? methodology?.config) ?? null) as ScienceConfig | null;
  const forcing = forcingAsset;
  const aisVessels = assets.filter((a) => a.kind === "ais_csv").length === 1
    ? Number(assets.find((a) => a.kind === "ais_csv")?.coverage?.vessels ?? NaN) || null : null;
  const transport = config?.transport;
  const metrics: [string, string][] = [
    ["Particles", transport?.members && transport.particles_per_member ? (transport.members * transport.particles_per_member).toLocaleString("en-US") : "–"],
    ["Ensemble members", transport?.members ? String(transport.members) : "–"],
    ["Lookback", transport?.horizon_hours ? `${transport.horizon_hours} h` : "–"],
    ["Time step", transport?.integration_step_s ? `${transport.integration_step_s / 60} min` : "–"],
  ];

  const decisionPanel = (
    <DecisionPanel detail={results?.decision ?? null} sensitivity={results?.sensitivity ?? null} refused={refused}
      counts={results ? { assessed: results.candidates.length,
        tested: results.candidates.filter((c) => c.final_score !== null).length } : null} />
  );
  const technical = (
    <div className="space-y-4">
      <RunConfiguration config={config} seed={results?.run.seed ?? null}
        methodologyId={results?.run.methodology_id ?? methodology?.methodology_id ?? null} recorded={!!results} />
      <TransportModel config={config} methodologyId={results?.run.methodology_id ?? methodology?.methodology_id ?? null} />
    </div>
  );

  const mapSection = section === "reconstruction" || section === "vessels" || section === "drift"
    || (section === "detection" && annotating);
  const labSection = section === "detection" && !annotating;
  const chips = (keys: ("wind" | "ocean" | "particles")[]) => keys.map((key) => ({
    key, on: on[key], toggle: () => setOn((now) => ({ ...now, [key]: !now[key] })),
    label: { wind: "Wind", ocean: "Currents", particles: "Particles" }[key],
    swatch: { wind: "#f59e0b", ocean: "#22d3ee", particles: "#fef08a" }[key],
  }));

  const mapCard = (
    <div hidden={!mapSection && !labSection}
      className={`flex min-h-[520px] min-w-0 flex-col overflow-hidden rounded-xl border border-slate-200 bg-white ${section === "vessels" ? "xl:order-first" : ""} xl:sticky xl:top-5 ${labSection ? "xl:h-auto" : "xl:h-[calc(100dvh-57px-2.5rem)] xl:min-h-[440px]"} xl:self-start`}>
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-4 py-2">
        <span className="font-display text-sm font-semibold text-slate-900">{MAP_TITLE[section]}</span>
        {section === "reconstruction" && <LayerChips testid="layer-chips" chips={chips(["particles", "wind", "ocean"])} />}
        {section === "drift" && <LayerChips testid="layer-chips" chips={chips(["wind", "ocean"])} />}
      </div>
      {section === "reconstruction" && <div className="border-b border-slate-200 p-2"><MetricRow testid="run-metrics" items={metrics} /></div>}
      {labSection && current && (
        <DetectionLab caseId={current.id} detection={activeDetection} slick={slick} sar={sarImage}
          picked={pickedCandidate} onPick={setPickedCandidate} />
      )}
      <div className={`${mapSection ? "flex" : "hidden"} min-h-0 flex-1 flex-col`}>
        <MapView data={layers} fitKey={`${caseId}-${slick?.id ?? ""}-${section}`} focus={imageFocus} onPickVessel={selectVessel}
          onPickCandidate={setPickedCandidate} drawing={drawing} layers={LEGEND[section]} />
      </div>
      {mapSection && (section === "reconstruction" || section === "vessels") && (
        <>
          {slice && (slice.quality !== "normal" || unavailable) && (
            <p role="status" className="border-t border-amber-200 bg-amber-50 px-4 py-1 text-xs text-amber-900">
              {slice.quality === "invalid" && "Invalid time: no origin density exists for this time. "}
              {slice.quality === "degraded" && "Degraded time: more than 20% of particle mass was lost. "}
              {unavailable && `Selected vessel position unavailable at this time (${unavailable.unavailable?.toLowerCase().replace("_", " ")}).`}
            </p>
          )}
          <Timeline slices={results?.slices ?? []} time={time} onChange={setChosenTime} />
        </>
      )}
      {section === "drift" && results && (
        <DriftBar forecast={results.forecast} hours={driftHour}
          onChange={(hours) => setForecastHour({ run: results.run.id, hours })} />
      )}
    </div>
  );

  return (
    <div className="flex min-h-0 min-w-0 max-w-full flex-1 flex-col bg-slate-100 text-slate-800 lg:flex-row">
      <aside aria-label="Research navigation" className="flex shrink-0 flex-col gap-3 border-b border-slate-200 bg-white p-3 lg:w-[272px] lg:overflow-y-auto lg:border-b-0 lg:border-r">
        <CasePanel cases={cases} selected={current} onSelect={selectCase}
          onCreated={(created) => {
            setCases((all) => [created, ...all]);
            selectCase(created.id);
            go("data");
          }} />
        {current && runs.length > 0 && (
          <label className="block px-1 text-xs font-medium text-slate-600">
            Investigation run
            <select data-testid="run-select" value={runId ?? ""} onChange={(e) => setRunId(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-[13px] text-slate-900">
              {runs.map((r) => (
                <option key={r.run_id} value={r.run_id}>
                  {utc(r.created_at)} · {r.job.state.toLowerCase()}{r.decision ? ` · ${DECISION_TITLES[r.decision.state]}` : ""}
                </option>
              ))}
            </select>
          </label>
        )}
        <nav aria-label="Research sections" data-testid="workflow">
          <ol className="grid grid-cols-2 gap-1 sm:grid-cols-3 lg:grid-cols-1">
            {SECTIONS.map((s, index) => (
              <li key={s.key}>
                <button type="button" onClick={() => go(s.key)} aria-current={section === s.key ? "step" : undefined}
                  data-testid={`section-${s.key}`} data-state={state[s.key]}
                  className={`flex w-full items-start gap-2.5 rounded-lg px-2.5 py-2 text-left transition-colors ${
                    section === s.key ? "bg-[#0b2a4a] text-white" : "text-slate-700 hover:bg-slate-100"}`}>
                  <span aria-hidden className={`mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[11px] font-semibold ${
                    section === s.key ? "bg-white text-[#0b2a4a]"
                      : state[s.key] === "done" ? "bg-emerald-100 text-emerald-800" : "bg-slate-100 text-slate-600 ring-1 ring-slate-300"}`}>
                    {state[s.key] === "done" && section !== s.key ? "✓" : index + 1}
                  </span>
                  <span className="min-w-0">
                    <span className="block text-[13px] font-semibold leading-tight">{s.title}</span>
                    <span className={`hidden text-xs leading-tight lg:block ${section === s.key ? "text-slate-300" : "text-slate-500"}`}>{s.sub}</span>
                  </span>
                </button>
              </li>
            ))}
          </ol>
        </nav>
        {next && (
          <div data-testid="next-step" className="rounded-lg border border-cyan-200 bg-cyan-50 px-3 py-2">
            <p className="text-xs font-semibold text-cyan-900">Next step</p>
            <p className="text-[13px] text-slate-700">{next[1]}</p>
            {next[2] && next[2] !== section && (
              <button type="button" onClick={() => go(next[2]!)} className="mt-1 text-[13px] font-medium text-cyan-800 hover:underline">
                Open {SECTIONS.find((s) => s.key === next[2])!.title}
              </button>
            )}
          </div>
        )}
        {error && (
          <div>
            <Problem error={error} />
            <button type="button" className="mt-1 text-xs text-slate-600 underline" onClick={() => setError(null)}>Dismiss</button>
          </div>
        )}
      </aside>

      <div data-testid="research-main" className="min-w-0 flex-1 lg:overflow-y-auto">
        <div className={`grid gap-4 p-4 xl:p-5 ${mapSection || labSection
          ? section === "vessels" ? "xl:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)]"
            : section === "detection" ? "xl:grid-cols-[minmax(360px,420px)_minmax(0,1fr)]"
            : "xl:grid-cols-[minmax(320px,380px)_minmax(0,1fr)]"
          : ""}`}>
          <div className="min-w-0 space-y-4">
            <header data-testid="section-header" className="flex flex-wrap items-end justify-between gap-2">
              <div>
                <p className="text-xs font-semibold uppercase tracking-wide text-cyan-800">Research mode · {SECTIONS.indexOf(meta) + 1} of 6</p>
                <h2 className="font-display text-2xl font-bold tracking-tight text-slate-900">{meta.title}</h2>
              </div>
              <details className="relative text-[13px]">
                <summary className="cursor-pointer text-slate-600 hover:text-slate-900">About this section</summary>
                <dl data-testid="module-explainer" className="absolute right-0 z-20 mt-1 w-[min(28rem,80vw)] space-y-1.5 rounded-xl border border-slate-200 bg-white p-3 shadow-lg">
                  {([["What it does", meta.does], ["Input", meta.input], ["Output", meta.output]] as const).map(([k, v]) => (
                    <div key={k}><dt className="text-xs font-semibold uppercase tracking-wide text-cyan-800">{k}</dt><dd className="text-slate-700">{v}</dd></div>
                  ))}
                </dl>
              </details>
            </header>

            {!current && section !== "evaluation" && (
              <EmptyState title="No investigation selected">Choose an investigation in the list on the left, or create a new case.</EmptyState>
            )}

            {current && (
              <>
                <div hidden={section !== "data"} className="space-y-3">
                  <DataSourcesVisual current={current} assets={assets} onExplore={() => go("detection")} onManage={() => setDrawer("data")} />
                </div>
                <Drawer open={drawer === "data"} title="Data management: uploads, provenance and hashes" onClose={() => setDrawer(null)} testid="data-drawer">
                  <IntakePanel key={`i-${current.id}`} current={current} assets={assets} onChanged={reloadInputs} />
                </Drawer>

                <div hidden={section !== "detection"} className="space-y-4">
                  <DetectionPanel key={`d-${current.id}`} current={current} assets={assets}
                    onDetection={setRanDetection} onSent={reloadInputs}
                    selected={pickedCandidate} onSelect={setPickedCandidate} />
                  <ObservationPanel key={`o-${current.id}`} current={current} slick={slick} onChanged={reloadInputs} />
                  <AnnotationPanel key={`a-${current.id}`} current={current} assets={assets}
                    annotation={annotation} onAnnotation={setAnnotation} onImage={setSarImage}
                    onSent={reloadInputs} onOpenChange={setAnnotating} />
                </div>

                <div hidden={section !== "reconstruction"} className="space-y-4">
                  <RunPanel key={`r-${current.id}`} current={current} assets={assets} slick={slick}
                    methodology={methodology} runs={runs} runId={runId} onSelectRun={setRunId}
                    onRunsChanged={reloadRuns} onRefused={setRefused} />
                  {(results || refused) && (
                    <Block title="Outcome of this run" testid="run-outcome">
                      <p className="text-[13px] text-slate-700">
                        {refused ? "The run was refused before execution: the supporting data do not cover the investigation."
                          : results?.decision.decision ? `Decision: ${DECISION_TITLES[results.decision.decision.state]}. ${results.candidates.length} vessels assessed.` : "No decision recorded."}
                      </p>
                      <Button className="mt-2" onClick={() => go("vessels")}>Open Vessel Analysis</Button>
                    </Block>
                  )}
                  <ParticleIllustration windage={transport?.windage_min !== undefined ? `${((transport.windage_min ?? 0) * 100).toFixed(0)}–${((transport.windage_max ?? 0) * 100).toFixed(0)} % of wind speed` : "see run configuration"} />
                  <Button onClick={() => setDrawer("technical")} data-testid="open-technical">Technical details: configuration and equations</Button>
                </div>
                <Drawer open={drawer === "technical"} title="Technical details" onClose={() => setDrawer(null)} testid="technical-drawer">
                  {technical}
                </Drawer>

                <div hidden={section !== "vessels"} className="space-y-4">
                  <VesselAnalysis observedSlick={(results?.forward.observed_footprint?.geometry as Geometry | undefined) ?? null}
                    run={results?.run ?? null} candidates={results?.candidates ?? null} selected={candidate} detail={detail}
                    hypotheses={hypotheses} shownHypothesis={shown ? hypothesisKey(shown) : null} time={time}
                    onSelect={selectVessel} onHypothesis={setHypothesis} onTime={setChosenTime}
                    availableVessels={aisVessels} decision={results?.decision ?? null} decisionPanel={decisionPanel} />
                </div>

                <div hidden={section !== "drift"} className="space-y-4">
                  <DriftPanels forecast={results?.forecast ?? null} hours={driftHour} forcing={forcing} />
                </div>
              </>
            )}

            <div hidden={section !== "evaluation"}>
              <ScientificEvaluation validation={results?.run.validation ?? methodology?.validation ?? null}
                evidence={current ? <EvidencePanel assets={assets} run={results?.run ?? null} /> : null} />
            </div>
          </div>
          {mapCard}
        </div>
      </div>
    </div>
  );
}
