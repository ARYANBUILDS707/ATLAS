"use client";

import type { Feature, FeatureCollection } from "geojson";
import { useCallback, useEffect, useMemo, useState } from "react";

import { CandidatesPanel, hypothesisKey } from "@/components/candidates-panel";
import { CasePanel } from "@/components/case-panel";
import { DecisionPanel } from "@/components/decision-panel";
import { type Annotation, AnnotationPanel, NO_ANNOTATION } from "@/components/annotation-panel";
import { DetectionPanel } from "@/components/detection-panel";
import { EvidencePanel } from "@/components/evidence-panel";
import { ForecastBar } from "@/components/forecast-bar";
import { IntakePanel, ObservationPanel } from "@/components/intake-panel";
import { type Drawing, type LayerData, MapView, type SarImage } from "@/components/map-view";
import { RunPanel } from "@/components/run-panel";
import { Timeline } from "@/components/timeline";
import { WorkflowSteps } from "@/components/workflow-steps";
import { Problem } from "@/components/ui";
import {
  api, ApiError, type Asset, type Candidate, type CandidateDetail, type Case,
  type DecisionDetail, type Forecast, type Forward, type Methodology, type Run, type RunItem,
  type SarCandidate, type Sensitivity, type Slice, type SliceInfo, type Slick,
} from "@/lib/api";

const TABS = ["Result", "Vessels", "Report"] as const;
type Tab = (typeof TABS)[number];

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

export function Dashboard() {
  const [cases, setCases] = useState<Case[]>([]);
  const [caseId, setCaseId] = useState<string | null>(null);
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
  const [tab, setTab] = useState<Tab>("Result");
  const [error, setError] = useState<ApiError | null>(null);
  const [candidateRegions, setCandidateRegions] = useState<SarCandidate[]>([]);
  const [sarOverlay, setSarOverlay] = useState<LayerData["overlay"]>(undefined);
  const [sarImage, setSarImage] = useState<SarImage | undefined>(undefined);
  const [annotation, setAnnotation] = useState<Annotation>(NO_ANNOTATION);
  const [forecastHour, setForecastHour] = useState<{ run: string; hours: number } | null>(null);
  const [pickedCandidate, setPickedCandidate] = useState<number | null>(null);

  const current = cases.find((c) => c.id === caseId) ?? null;
  const fail = useCallback((problem: unknown) => setError(problem as ApiError), []);

  useEffect(() => {
    api.cases().then((r) => {
      setCases(r.items);
      // Opened from Overview or Reports: /investigations?case=<id>
      const wanted = new URLSearchParams(window.location.search).get("case");
      if (wanted && r.items.some((c) => c.id === wanted)) setCaseId(wanted);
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
    setAnnotation(NO_ANNOTATION);
    setSarImage(undefined);
    setAssets([]);
    setSlick(null);
    setRuns([]);
    setRunId(null);
    setRefused(null);
    setError(null);
    setCandidateRegions([]);
    setPickedCandidate(null);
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
  }, []);

  const hypotheses = useMemo(
    () => results?.forward.candidates.find((c) => c.vessel_id === vessel)?.hypotheses ?? [],
    [results, vessel],
  );
  const shown =
    hypotheses.find((h) => hypothesisKey(h) === hypothesis) ??
    hypotheses.find((h) => h.hypothesis.best) ?? null;

  // Off by default: forward drift is a separate simulation, never part of the origin timeline.
  const driftHour = results && forecastHour?.run === results.run.id ? forecastHour.hours : 0;

  const layers = useMemo<LayerData>(() => {
    const box = current?.bounding_box;
    const marked = (feature: Feature): Feature => ({
      ...feature,
      properties: { ...feature.properties, selected: feature.properties?.vessel_id === vessel },
    });
    const tracks = results?.tracks.features ?? [];
    return {
      domain: collection([box && {
        type: "Feature", properties: {},
        geometry: { type: "Polygon", coordinates: [[
          [box.min_lon, box.min_lat], [box.max_lon, box.min_lat], [box.max_lon, box.max_lat],
          [box.min_lon, box.max_lat], [box.min_lon, box.min_lat],
        ]] },
      }]),
      slick: collection([slick && { type: "Feature", properties: {}, geometry: slick.geometry }]),
      density: slice?.density,
      regions: slice?.regions,
      tracks: collection(tracks.filter((f) => f.properties?.kind === "interpolation_supported").map(marked)),
      reports: collection(tracks.filter((f) => f.properties?.kind === "observed").map(marked)),
      positions: collection((slice?.vessels ?? []).map((v) => v.lon === null || v.lat === null ? null : marked({
        type: "Feature",
        properties: { vessel_id: v.vessel_id, status: v.status },
        geometry: { type: "Point", coordinates: [v.lon, v.lat] },
      }))),
      footprint: collection([shown?.footprint]),
      forecast: driftHour ? collection(
        results!.forecast.contours.features.filter((f) => f.properties?.hours_after === driftHour),
      ) : undefined,
      candidates: collection(candidateRegions.map((c) => ({
        type: "Feature", properties: { rank: c.rank, selected: c.rank === pickedCandidate },
        geometry: c.geometry,
      }))),
      overlay: sarOverlay,
      sar: sarImage,
      annotation: annotationLayer(annotation),
    };
  }, [current, slick, slice, results, vessel, shown, candidateRegions, driftHour, sarOverlay,
    sarImage, annotation, pickedCandidate]);

  const drawing = useMemo<Drawing>(() => ({
    active: annotation.drawing,
    onAdd: (point) => setAnnotation((a) => (a.drawing ? { ...a, vertices: [...a.vertices, point] } : a)),
    onMove: (index, point) => setAnnotation((a) => ({
      ...a, vertices: a.vertices.map((v, i) => (i === index ? point : v)),
    })),
  }), [annotation.drawing]);

  const unavailable = slice?.vessels.find((v) => v.vessel_id === vessel && v.status === "UNAVAILABLE");

  const has = (kind: string) => assets.some((a) => a.kind === kind);
  const steps = [
    { label: "Choose investigation", done: !!current },
    { label: "Add data", done: has("ais_csv") && has("forcing_nc") && (has("sar_geotiff") || !!slick) },
    { label: "Detect possible oil spills", done: !!sarOverlay || candidateRegions.length > 0 || !!slick },
    { label: "Inspect candidates", done: pickedCandidate !== null || !!slick },
    { label: "Review observation", done: slick?.review_status === "accepted" },
    { label: "Check supporting data", done: runs.length > 0 || !!refused },
    { label: "Trace origin and test vessels", done: runs.some((r) => r.job.state === "SUCCEEDED") },
    { label: "Explore results", done: !!results },
    { label: "Export report", done: !!results && tab === "Report" },
  ];

  const investigated = runs.some((r) => r.job.state === "SUCCEEDED");
  const next = steps.find((st) => !st.done);
  const NEXT_HINT: Record<string, string> = {
    "Choose investigation": "Pick a saved investigation or create a new one.",
    "Add data": "Upload the satellite image, vessel (AIS) reports and wind/current data.",
    "Detect possible oil spills": "Run a detector on the satellite image.",
    "Inspect candidates": "Select a detected region on the map or in the list.",
    "Review observation": "Send a candidate to review, then accept or reject it. ATLAS never accepts on its own.",
    "Check supporting data": "Check that wind and current data cover the drift area.",
    "Trace origin and test vessels": "Start the investigation.",
    "Explore results": "Open the result: possible origin, vessels checked and the decision.",
    "Export report": "Open the Report tab to download the PDF and evidence package.",
  };

  return (
    <div className="flex min-h-0 min-w-0 max-w-full flex-1 flex-col">
    <WorkflowSteps steps={steps} blocked={!!refused} />
    <div className="grid flex-1 grid-cols-1 lg:min-h-0 lg:grid-cols-[340px_minmax(0,1fr)_420px] 2xl:grid-cols-[360px_minmax(0,1fr)_480px]">
      <aside aria-label="Case and investigation control" className="border-r border-line bg-panel lg:overflow-y-auto">
        {error && (
          <div className="p-3">
            <Problem error={error} />
            <button type="button" className="mt-1 text-xs underline" onClick={() => setError(null)}>Dismiss</button>
          </div>
        )}
        {next && (
          <div data-testid="next-step" className="m-3 rounded-md border border-cyan-700/70 bg-cyan-950/30 px-3 py-2">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-cyan-300">Next step</p>
            <p className="text-sm text-slate-100">{next.label}</p>
            <p className="text-xs text-slate-400">{NEXT_HINT[next.label]}</p>
          </div>
        )}
        <CasePanel cases={cases} selected={current} onSelect={selectCase}
          onCreated={(created) => {
            setCases((all) => [created, ...all]);
            selectCase(created.id);
          }} />
        {current && (
          <>
            <IntakePanel key={`i-${current.id}-${investigated}`} collapsed={investigated} current={current} assets={assets} onChanged={reloadInputs} />
            <DetectionPanel key={`d-${current.id}-${investigated}`} collapsed={investigated} current={current} assets={assets}
              onCandidates={setCandidateRegions} onOverlay={setSarOverlay} onSent={reloadInputs}
              selected={pickedCandidate} onSelect={setPickedCandidate} />
            <ObservationPanel key={`o-${current.id}-${investigated}`} collapsed={investigated} current={current} slick={slick} onChanged={reloadInputs} />
            <RunPanel key={`r-${current.id}`} current={current} assets={assets} slick={slick}
              methodology={methodology} runs={runs} runId={runId} onSelectRun={setRunId}
              onRunsChanged={reloadRuns} onRefused={setRefused} />
            <AnnotationPanel key={`a-${current.id}`} current={current} assets={assets}
              annotation={annotation} onAnnotation={setAnnotation} onImage={setSarImage}
              onSent={reloadInputs} />
          </>
        )}
      </aside>

      <div className="flex min-h-[560px] min-w-0 flex-col lg:min-h-0 lg:overflow-y-auto">
        <MapView data={layers} fitKey={`${caseId}-${slick?.id ?? ""}`} onPickVessel={selectVessel}
          onPickCandidate={setPickedCandidate} drawing={drawing} />
        {slice && (slice.quality !== "normal" || unavailable) && (
          <p role="status" className="border-t border-amber-900 bg-amber-950/40 px-4 py-1 text-xs text-amber-200">
            {slice.quality === "invalid" && "Invalid slice: no origin density exists for this time. "}
            {slice.quality === "degraded" && "Degraded slice: more than 20% of particle mass was lost. "}
            {unavailable && `Selected vessel position unavailable at this time (${unavailable.unavailable?.toLowerCase().replace("_", " ")}).`}
          </p>
        )}
        <Timeline slices={results?.slices ?? []} time={time} onChange={setChosenTime} />
        {results && (
          <ForecastBar forecast={results.forecast} hours={driftHour}
            onChange={(hours) => setForecastHour({ run: results.run.id, hours })} />
        )}
      </div>

      <aside aria-label="Results" className="flex flex-col border-l border-line bg-panel lg:min-h-0">
        <div role="tablist" aria-label="Result sections" className="flex border-b border-line">
          {TABS.map((name) => (
            <button key={name} type="button" role="tab" aria-selected={tab === name}
              onClick={() => setTab(name)}
              className={`flex-1 px-3 py-2.5 text-xs font-medium transition-colors ${tab === name ? "border-b-2 border-cyan-400 text-white" : "text-muted hover:text-slate-200"}`}>
              {name}
            </button>
          ))}
        </div>
        <div role="tabpanel" aria-label={tab} className="lg:overflow-y-auto">
          {tab === "Result" && (
            <DecisionPanel detail={results?.decision ?? null} sensitivity={results?.sensitivity ?? null} refused={refused}
              counts={results ? { assessed: results.candidates.length,
                tested: results.candidates.filter((c) => c.final_score !== null).length } : null} />
          )}
          {tab === "Vessels" && (
            <CandidatesPanel runId={runId} candidates={results?.candidates ?? null} selected={candidate} detail={detail}
              hypotheses={hypotheses} shownHypothesis={shown ? hypothesisKey(shown) : null} time={time}
              onSelect={selectVessel} onHypothesis={setHypothesis} onTime={setChosenTime} />
          )}
          {tab === "Report" && <EvidencePanel assets={assets} run={results?.run ?? null} />}
        </div>
      </aside>
    </div>
    </div>
  );
}
