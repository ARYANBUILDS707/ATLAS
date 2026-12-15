"use client";

import type { Feature, FeatureCollection } from "geojson";
import { useEffect, useMemo, useState } from "react";

import { type LayerData, MapView } from "@/components/map-view";
import { CasePicker, ErrorNote, Fact, LinkButton, Page, Panel, Primary, Secondary, Status, TypeTag } from "@/components/product/kit";
import { api, type Job, type Methodology, type PreflightResult, type Slick, type VesselBehaviour } from "@/lib/api";
import {
  type Box, boxOf, DECISION_PLAIN, friendly, STAGE_TEXT, type RunResults, km2, useCaseBundle, useCases, useRunResults, useSelectedCase,
  useSlice, utcText,
} from "@/lib/product";

const TABS = ["Possible origin", "Vessel evidence", "Possible movement", "Summary"] as const;
type Tab = (typeof TABS)[number];
const STAGES = ["backtracking", "ais_correlation", "ranking", "forward_testing", "forecasting", "reporting", "publishing"];
const fc = (features: (Feature | null | undefined)[]): FeatureCollection =>
  ({ type: "FeatureCollection", features: features.filter((f): f is Feature => !!f?.geometry) });

function hoursBefore(obs: string, t: string) {
  const h = (Date.parse(obs) - Date.parse(t)) / 3.6e6;
  return h <= 0.01 ? "at the observation" : `${h.toFixed(1)} h before the observation`;
}

export function InvestigationPage() {
  const { cases } = useCases();
  const [caseId, setCaseId] = useSelectedCase();
  const [version, setVersion] = useState(0);
  const { bundle, error: loadError } = useCaseBundle(caseId, version);
  const [methodology, setMethodology] = useState<Methodology | null>(null);
  const [preflight, setPreflight] = useState<{ key: string; value: PreflightResult } | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState<{ text: string; detail: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [tab, setTab] = useState<Tab>("Summary");

  useEffect(() => {
    api.methodology().then(setMethodology).catch(() => {});
  }, []);

  const c = bundle?.case ?? null;
  const slick = bundle?.slick ?? null;
  const forcing = bundle?.assets.filter((a) => a.kind === "forcing_nc").at(-1) ?? null;
  const ais = bundle?.assets.filter((a) => a.kind === "ais_csv") ?? [];
  const done = bundle?.runs.find((r) => r.job.state === "SUCCEEDED") ?? null;
  const active = bundle?.runs.find((r) => ["QUEUED", "RUNNING"].includes(r.job.state)) ?? null;
  const { results } = useRunResults(done?.run_id ?? null);
  const accepted = slick?.review_status === "accepted";

  // Environmental coverage is checked automatically once the observation is accepted.
  const preflightKey = `${slick?.id}|${forcing?.id}|${c?.horizon_hours}`;
  useEffect(() => {
    let stale = false;
    if (!c || !slick || !forcing || !methodology || !accepted || done) return;
    const config = structuredClone(methodology.config) as { transport: { horizon_hours: number } };
    config.transport.horizon_hours = c.horizon_hours;
    api.preflight(c.id, { slick_id: slick.id, forcing_asset_id: forcing.id, config })
      .then((value) => !stale && setPreflight({ key: preflightKey, value }))
      .catch((e) => !stale && setError(friendly(e)));
    return () => {
      stale = true;
    };
  }, [c, slick, forcing, methodology, accepted, done, preflightKey]);
  const coverage = preflight?.key === preflightKey ? preflight.value.report : null;

  // Live progress of a queued or running investigation.
  const watching = job && ["QUEUED", "RUNNING"].includes(job.state) ? job : null;
  const jobId = active?.job.id ?? watching?.id ?? null;
  useEffect(() => {
    if (!jobId) return;
    let stopped = false;
    const poll = async () => {
      try {
        const next = await api.job(jobId);
        if (stopped) return;
        setJob(next);
        if (!["QUEUED", "RUNNING"].includes(next.state)) {
          setVersion((v) => v + 1);
          return;
        }
      } catch (e) {
        if (!stopped) setError(friendly(e));
      }
      if (!stopped) window.setTimeout(poll, 1000);
    };
    void poll();
    return () => {
      stopped = true;
    };
  }, [jobId]);

  const checks: [string, boolean | null, string][] = c ? [
    ["Observation reviewed and accepted", accepted, accepted ? "Accepted by a reviewer." : slick ? `Current state: ${slick.review_status}. Review it on the Detection page.` : "No observation yet. Detect and review one first."],
    ["Wind and ocean-current data", !!forcing, forcing ? `${forcing.provider ?? "provided"}` : "Not loaded."],
    ["Vessel (AIS) reports", ais.length > 0, ais.length ? `${ais.reduce((n, a) => n + Number(a.coverage?.accepted ?? 0), 0).toLocaleString()} reports, ${ais.map((a) => Number(a.coverage?.vessels ?? 0)).reduce((a, b) => a + b, 0)} vessels` : "Not loaded."],
    ["Data covers the drift area and time", done ? true : coverage ? coverage.passed : null,
      done ? "Checked when the investigation ran." : coverage ? (coverage.passed ? "Wind and current data cover the whole area the slick may have drifted through." : "More wind and ocean-current data is needed before this investigation can run.") : accepted && forcing ? "Checking…" : "Checked once the observation is accepted."],
  ] : [];
  const ready = !!c && accepted && !!forcing && ais.length > 0 && coverage?.passed === true && !active && !watching;

  const start = async () => {
    if (!c || !slick || !forcing) return;
    setBusy(true);
    setError(null);
    try {
      const started = await api.startRun(c.id, { slick_id: slick.id, forcing_asset_id: forcing.id, horizon_hours: c.horizon_hours, seed: 1 });
      setJob({ id: started.job_id, state: "QUEUED" } as Job);
      setVersion((v) => v + 1);
    } catch (e) {
      setError(friendly(e));
    } finally {
      setBusy(false);
    }
  };

  const progress = watching ?? (active ? job ?? active.job : null);
  const aisReports = ais.reduce((n, a) => n + Number(a.coverage?.accepted ?? 0), 0);
  const aisVessels = ais.reduce((n, a) => n + Number(a.coverage?.vessels ?? 0), 0);
  return (
    <Page testid="investigation-page" title="Investigation"
      intro="Trace the slick back in time, check which recorded vessels passed the possible origin, and test them as sources. Results are leads for experts, never proof.">
      <div className="mb-4 flex flex-wrap items-end gap-4 rounded-xl border border-slate-200 bg-white p-4">
        <div className="min-w-[280px] flex-1">
          <CasePicker label="Investigation" cases={cases} value={caseId} onChange={(id) => { setCaseId(id); setJob(null); setPreflight(null); }} />
        </div>
        <div className="flex flex-wrap items-center gap-3">
          {c && <TypeTag c={c} />}
          {done && <Status tone="ok" testid="investigation-status">Complete</Status>}
          {progress && <Status tone="wait" testid="investigation-status">Running</Status>}
          {c && !done && !progress && (accepted
            ? <Primary disabled={!ready || busy} onClick={() => void start()} data-testid="run-investigation">Run investigation</Primary>
            : <LinkButton primary href={`/detection?case=${c.id}`}>Review the observation first</LinkButton>)}
        </div>
        {loadError && <p className="w-full text-sm text-red-700">Could not load this investigation. Reload the page.</p>}
        {error && <div className="w-full"><ErrorNote error={error} /></div>}
      </div>

      {c && !done && !progress && (
        <Panel title="Before running" testid="readiness-panel">
          <ul className="grid grid-cols-[minmax(0,1fr)] gap-x-8 gap-y-2 md:grid-cols-2">
            {checks.map(([label, ok, text]) => (
              <li key={label} className="flex items-start gap-2 text-sm" data-testid="readiness-check">
                <span aria-hidden className={`mt-1.5 h-2.5 w-2.5 shrink-0 rounded-full ${ok === true ? "bg-emerald-500" : ok === false ? "bg-amber-500" : "bg-slate-300"}`} />
                <span><span className="font-medium text-slate-900">{label}.</span> <span className="text-slate-600">{text}</span>
                  <span className="sr-only">{ok ? "ready" : "not ready"}</span></span>
              </li>
            ))}
          </ul>
          {!ready && <p className="mt-3 text-xs text-slate-500">&ldquo;Run investigation&rdquo; becomes available once every item is ready.</p>}
        </Panel>
      )}
      {progress && (
        <Panel title="Investigation in progress" testid="readiness-panel">
          <ol className="grid gap-1.5 sm:grid-cols-2" data-testid="progress">
            {STAGES.map((s) => {
              const at = STAGES.indexOf(progress.stage ?? "");
              const i = STAGES.indexOf(s);
              const state = progress.state === "QUEUED" ? "waiting" : i < at ? "done" : i === at ? "running" : "waiting";
              return (
                <li key={s} className="flex items-center gap-2 text-sm">
                  <span aria-hidden className={`h-2.5 w-2.5 rounded-full ${state === "done" ? "bg-emerald-500" : state === "running" ? "animate-pulse bg-sky-500" : "bg-slate-300"}`} />
                  <span className={state === "waiting" ? "text-slate-400" : "text-slate-800"}>{STAGE_TEXT[s]}</span>
                </li>
              );
            })}
          </ol>
        </Panel>
      )}
      {job && ["FAILED", "CANCELLED"].includes(job.state) && (
        <ErrorNote error={{ text: `The investigation ${job.state.toLowerCase()}. You can run it again once the cause is fixed.`, detail: job.error_message ?? "no detail" }} />
      )}
      {done && <span data-testid="readiness-panel" className="sr-only">Investigation complete. Observation accepted. Wind and current data, vessel reports and coverage were checked when it ran.</span>}

      {results && c && (
        <>
          <div role="tablist" aria-label="Investigation results" className="mb-4 mt-4 flex flex-wrap gap-1 rounded-xl border border-slate-200 bg-white p-1">
            {TABS.map((t) => (
              <button key={t} type="button" role="tab" aria-selected={tab === t} onClick={() => setTab(t)}
                className={`flex-1 rounded-lg px-4 py-2 text-sm font-semibold ${tab === t ? "bg-[#0b2a4a] text-white" : "text-slate-600 hover:bg-slate-100"}`}>
                {t}
              </button>
            ))}
          </div>
          {tab === "Summary" && <Summary results={results} slick={slick} ais={{ reports: aisReports, vessels: aisVessels }} />}
          {tab === "Possible origin" && <Origin results={results} slickGeometry={slick?.geometry} observation={c.observation_time} />}
          {tab === "Vessel evidence" && <Vessels results={results} slickGeometry={slick?.geometry} />}
          {tab === "Possible movement" && <Movement results={results} slickGeometry={slick?.geometry} observation={c.observation_time} />}
        </>
      )}
    </Page>
  );
}

function Summary({ results, slick, ais }: { results: RunResults; slick: Slick | null; ais: { reports: number; vessels: number } }) {
  const { run, candidates, decision, forecast } = results;
  const state = decision.decision?.state ?? "BLOCKED";
  const plain = DECISION_PLAIN[state];
  const tested = candidates.filter((x) => x.final_score !== null).length;
  return (
    <div className="grid gap-4 grid-cols-[minmax(0,1fr)] lg:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]" data-testid="summary-tab">
      <Panel title="Result">
        <p className="text-lg font-semibold text-slate-900" data-testid="decision-plain">{plain?.title ?? state}</p>
        <p className="mt-2 text-sm text-slate-700">{plain?.body}</p>
        <div className="mt-3 flex flex-wrap gap-2">
          <a className="rounded-lg bg-[#0b2a4a] px-4 py-2 text-sm font-semibold text-white" href={api.evidenceUrl(run.id, "report")}>Download PDF report</a>
          <a className="rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-700" href={api.evidenceUrl(run.id, "package")}>Evidence package</a>
        </div>

        <div className="mt-4 rounded-lg bg-slate-50 p-3 text-sm text-slate-700" data-testid="decision-summary">
          <p className="font-medium text-slate-900">What ATLAS did</p>
          <p className="mt-1">Traced the slick back in time to possible origin areas, checked {candidates.length} vessels with recorded positions, and simulated {tested} of them as possible sources.</p>
        </div>
        <div className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
          <p className="font-medium">How certain is this?</p>
          <p className="mt-1">The method has not passed its own validation tests ({decision.validation.scientific_validation.toLowerCase()}): in tests it sometimes pointed to the wrong vessel and missed the right one. Treat every result as a starting point for an expert, and an unknown or non-vessel source as always possible.</p>
        </div>
      </Panel>
      <Panel title="Key facts">
        <Fact label="Observed slick area">{km2(slick?.metrics?.area_m2)}</Fact>
        <Fact label="Location">{slick?.metrics ? `${slick.metrics.centroid_lat.toFixed(3)}° N, ${Math.abs(slick.metrics.centroid_lon).toFixed(3)}° ${slick.metrics.centroid_lon < 0 ? "W" : "E"}` : "–"}</Fact>
        <Fact label="Vessels assessed">{candidates.length}</Fact>
        <Fact label="Simulated as possible sources">{tested}</Fact>
        <Fact label="Traced back">{run.config?.transport?.horizon_hours ?? "–"} h</Fact>
        <Fact label="Possible future movement">{forecast.status === "AVAILABLE" ? `${forecast.hours} h simulated` : "not available"}</Fact>
        <Fact label="Vessel reports used">{ais.reports ? `${ais.reports.toLocaleString()} from ${ais.vessels} vessels` : "–"}</Fact>
        <Fact label="Completed">{utcText(run.job.finished_at)}</Fact>
        <details className="mt-2 text-xs text-slate-500">
          <summary className="cursor-pointer">Technical identifiers</summary>
          <p className="mt-1 break-all">Run {run.id}</p>
          <p className="break-all">Method {run.methodology_id}</p>
          <p className="break-all">Code {run.code_commit}</p>
        </details>
      </Panel>
    </div>
  );
}

function Origin({ results, slickGeometry, observation }: { results: RunResults; slickGeometry?: unknown; observation: string }) {
  const times = useMemo(() => results.slices.map((s) => s.time), [results]);
  const [index, setIndex] = useState(Math.max(0, times.length - 1));
  const [playing, setPlaying] = useState(false);
  useEffect(() => {
    if (!playing) return;
    const timer = window.setTimeout(() => setIndex((i) => (i <= 0 ? times.length - 1 : i - 1)), 600);
    return () => window.clearTimeout(timer);
  }, [playing, index, times.length]);
  const time = times[index] ?? null;
  const slice = useSlice(results.run.id, time);
  const layers: LayerData = {
    slick: fc([slickGeometry ? { type: "Feature", properties: {}, geometry: slickGeometry as Feature["geometry"] } : null]),
    density: slice?.density, regions: slice?.regions,
    tracks: fc(results.tracks.features.filter((f) => f.properties?.kind === "interpolation_supported")),
  };
  const transport = results.run.config?.transport as { members?: number; particles_per_member?: number; horizon_hours?: number } | undefined;
  return (
    <div className="grid gap-4 grid-cols-[minmax(0,1fr)] xl:grid-cols-[minmax(0,1fr)_340px]" data-testid="origin-tab">
      <div className="flex h-[calc(100dvh-400px)] min-h-[340px] flex-col overflow-hidden rounded-xl border border-slate-200 bg-white">
        <div className="flex min-h-0 flex-1 flex-col"><MapView data={layers} fitKey={`origin-${results.run.id}`} defaultBasemap="osm" compact /></div>
        <div className="flex flex-wrap items-center gap-3 border-t border-slate-200 px-4 py-2.5">
          <Secondary onClick={() => setPlaying(!playing)}>{playing ? "Pause" : "Play backwards"}</Secondary>
          <input type="range" min={0} max={Math.max(0, times.length - 1)} value={index} aria-label="Time before the observation"
            onChange={(e) => { setPlaying(false); setIndex(Number(e.target.value)); }} className="min-w-0 flex-1 accent-sky-700" />
          <output className="min-w-[11rem] text-right text-sm font-semibold text-slate-800" data-testid="origin-time">{time ? hoursBefore(observation, time) : "–"}</output>
        </div>
      </div>
      <Panel title="Possible origin">
        <p className="text-sm font-medium text-slate-900">This area represents possible earlier locations of the observed slick.</p>
        <p className="mt-2 text-sm text-slate-700">Move the slider to see where the oil could have been at earlier times, under the recorded wind and currents. Grey lines are recorded vessel tracks.</p>
        <p className="mt-2 text-sm text-slate-500">The areas depend on the model and the supplied data. They are not probability regions and do not say how old the slick is.</p>
        <details className="mt-3 text-sm" data-testid="origin-technical">
          <summary className="cursor-pointer text-slate-500">Technical details</summary>
          <p className="mt-1 text-xs text-slate-600">An ensemble of {transport?.members ?? "–"} model variants with {transport?.particles_per_member ?? "–"} particles each ({(transport?.members ?? 0) * (transport?.particles_per_member ?? 0) || "–"} in total) was run backwards for {transport?.horizon_hours ?? "–"} h with different windage, current bias and diffusivity. The blue shading is the density of particle positions; the solid outline holds 50% and the dashed outline 90% of the particles.</p>
        </details>
      </Panel>
    </div>
  );
}

function Vessels({ results, slickGeometry }: { results: RunResults; slickGeometry?: unknown }) {
  const relevant = results.candidates.filter((x) => x.final_score !== null || x.selection === "SHORTLISTED");
  const [chosen, setChosen] = useState<string | null>(relevant[0]?.id ?? null);
  const [all, setAll] = useState(false);
  const [near, setNear] = useState<Record<string, VesselBehaviour | null>>({});
  useEffect(() => {
    let live = true;
    Promise.all(relevant.map((x) => api.behaviour(results.run.id, x.id).then((b) => [x.id, b] as const).catch(() => [x.id, null] as const)))
      .then((rows) => live && setNear(Object.fromEntries(rows)));
    return () => { live = false; };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [results.run.id]);
  const pick = results.candidates.find((x) => x.id === chosen) ?? null;
  const layers: LayerData = {
    slick: fc([slickGeometry ? { type: "Feature", properties: {}, geometry: slickGeometry as Feature["geometry"] } : null]),
    tracks: fc(results.tracks.features.filter((f) => f.properties?.kind === "interpolation_supported").map((f) => ({
      ...f, properties: { ...f.properties, selected: f.properties?.vessel_id === pick?.vessel_id } }))),
  };
  const approach = (id: string) => {
    const a = near[id]?.closest_approach_to_origin_area;
    return a ? `${a.distance_m === 0 ? "inside the area" : `${(a.distance_m / 1000).toFixed(1)} km away`}, ${near[id]!.hours_before_observation_at_closest_approach} h before` : "–";
  };
  const meaning = (x: (typeof relevant)[number]) => {
    const f = x.forward_median_iou;
    if (f === null) return "Not simulated as a source.";
    return f < 0.2 ? "Its simulated release did not match the observed slick well." : "Its simulated release matches the observed slick better than most.";
  };
  return (
    <div className="grid gap-4 grid-cols-[minmax(0,1fr)] xl:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)]" data-testid="vessels-tab">
      <div className="flex min-w-0 flex-col gap-4">
        <Panel title={`Vessels tested as possible sources (${relevant.length})`}>
          <p className="mb-3 text-sm text-slate-600">{results.candidates.length} vessels with recorded positions were assessed; these {relevant.length} were close enough to the possible origin to be simulated. No vessel is labelled responsible.</p>
          <div className="overflow-x-auto rounded-lg border border-slate-200">
            <table className="w-full text-left text-sm" data-testid="vessel-table">
              <thead className="bg-slate-50 text-xs font-semibold text-slate-600">
                <tr><th className="px-3 py-2">Vessel</th><th className="px-3 py-2">Matches possible origin</th>
                  <th className="px-3 py-2">Simulated release matches slick</th><th className="px-3 py-2">Closest approach</th></tr>
              </thead>
              <tbody>
                {relevant.map((x) => (
                  <tr key={x.id} data-testid="vessel-card" onClick={() => setChosen(x.id)} tabIndex={0}
                    onKeyDown={(e) => { if (e.key === "Enter") setChosen(x.id); }}
                    className={`cursor-pointer border-t border-slate-100 ${chosen === x.id ? "bg-sky-50" : "hover:bg-slate-50"}`}>
                    <td className="px-3 py-2 font-mono text-slate-900">{x.vessel_id}</td>
                    <td className="px-3 py-2">{x.preliminary_score === null ? "–" : `${Math.round(x.preliminary_score * 100)}%`}</td>
                    <td className="px-3 py-2">{x.forward_median_iou === null ? "not tested" : `${Math.round(x.forward_median_iou * 100)}%`}</td>
                    <td className="px-3 py-2 text-slate-600">{approach(x.id)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-2 text-xs text-slate-500">Percentages are evidence compatibility on a 0 to 100% scale, not the probability that a vessel caused the spill.</p>
          <button type="button" className="mt-3 text-sm font-medium text-sky-700 hover:underline" onClick={() => setAll(!all)} data-testid="show-all-vessels">
            {all ? "Hide" : "Show"} all {results.candidates.length} assessed vessels
          </button>
          {all && (
            <div className="mt-2 max-h-64 overflow-auto rounded-lg border border-slate-200">
              <table className="w-full text-left text-xs">
                <thead className="sticky top-0 bg-slate-50 text-slate-500"><tr><th className="px-2 py-1.5">Vessel</th><th className="px-2 py-1.5">Outcome</th></tr></thead>
                <tbody>{results.candidates.map((x) => (
                  <tr key={x.id} className="border-t border-slate-100"><td className="px-2 py-1 font-mono">{x.vessel_id}</td>
                    <td className="px-2 py-1 text-slate-600">{x.selection === "SHORTLISTED" ? "tested as a source" : (x.selection ?? "excluded").toLowerCase().replaceAll("_", " ")}{x.exclusions.length ? `: ${x.exclusions.join(", ").toLowerCase().replaceAll("_", " ")}` : ""}</td></tr>
                ))}</tbody>
              </table>
            </div>
          )}
        </Panel>
        {pick && <VesselStory runId={results.run.id} candidateId={pick.id} vessel={pick.vessel_id} meaning={meaning(pick as (typeof relevant)[number])} />}
      </div>
      <div className="h-[calc(100dvh-400px)] min-h-[340px] self-start overflow-hidden rounded-xl border border-slate-200 bg-white flex flex-col xl:sticky xl:top-0">
        <MapView data={layers} fitKey={`vessels-${results.run.id}`} defaultBasemap="osm" compact />
      </div>
    </div>
  );
}

function VesselStory({ runId, candidateId, vessel, meaning }: { runId: string; candidateId: string; vessel: string; meaning: string }) {
  const [b, setB] = useState<{ id: string; value: VesselBehaviour | null } | null>(null);
  useEffect(() => {
    let live = true;
    api.behaviour(runId, candidateId).then((value) => live && setB({ id: candidateId, value })).catch(() => live && setB({ id: candidateId, value: null }));
    return () => { live = false; };
  }, [runId, candidateId]);
  const v = b?.id === candidateId ? b.value : null;
  const ca = v?.closest_approach_to_origin_area;
  return (
    <Panel title={`Why ${vessel} was considered`} testid="vessel-story">
      {!b || b.id !== candidateId ? <p className="text-sm text-slate-500">Loading…</p> : !v ? <p className="text-sm text-slate-500">Not available for this run.</p> : (
        <>
          <Fact label="Closest to the possible origin">{ca ? (ca.distance_m === 0 ? "inside it" : `${(ca.distance_m / 1000).toFixed(2)} km away`) : "never near it"}</Fact>
          <Fact label="When">{ca ? `${utcText(ca.time)}, ${v.hours_before_observation_at_closest_approach} h before` : "–"}</Fact>
          <Fact label="Recorded positions">{v.reports} reports, longest gap {v.max_report_gap_minutes ?? "–"} min</Fact>
          <Fact label="Filled in between reports">{v.interpolated_sample_fraction === null ? "–" : `${Math.round(v.interpolated_sample_fraction * 100)}% of times`}</Fact>
          <Fact label="Movement">{v.derived_speed_knots ? `about ${v.derived_speed_knots.median} knots` : "–"}</Fact>
          <p className="mt-2 text-sm text-slate-700">{meaning}</p>
          <p className="mt-1 text-xs text-slate-500">Passing the possible origin at the right time is context, not evidence of a discharge.</p>
        </>
      )}
    </Panel>
  );
}

function Movement({ results, slickGeometry, observation }: { results: RunResults; slickGeometry?: unknown; observation?: string }) {
  const f = results.forecast;
  const hours = useMemo(() => [...new Set(f.contours.features.map((x) => Number(x.properties?.hours_after)))].sort((a, b) => a - b), [f]);
  const [h, setH] = useState(hours.at(-1) ?? 0);
  const layers: LayerData = {
    slick: fc([slickGeometry ? { type: "Feature", properties: {}, geometry: slickGeometry as Feature["geometry"] } : null]),
    forecast: fc(f.contours.features.filter((x) => Number(x.properties?.hours_after) === h)),
  };
  // Frame the slick and every simulated drift outline, not just the slick.
  const focus = useMemo(() => {
    const boxes = [slickGeometry, ...f.contours.features.map((x) => x.geometry)].map((g) => boxOf(g)).filter((b): b is Box => !!b);
    if (!boxes.length) return null;
    return { key: `move-${results.run.id}`, box: [Math.min(...boxes.map((b) => b[0])), Math.min(...boxes.map((b) => b[1])),
      Math.max(...boxes.map((b) => b[2])), Math.max(...boxes.map((b) => b[3]))] as Box };
  }, [f, slickGeometry, results.run.id]);
  return (
    <div className="grid gap-4 grid-cols-[minmax(0,1fr)] xl:grid-cols-[minmax(0,1fr)_340px]" data-testid="movement-tab">
      <div className="flex h-[calc(100dvh-400px)] min-h-[340px] flex-col overflow-hidden rounded-xl border border-slate-200 bg-white">
        <div className="flex min-h-0 flex-1 flex-col"><MapView data={layers} fitKey={`move-${results.run.id}`} defaultBasemap="osm" compact focus={focus} /></div>
        {f.status === "AVAILABLE" && hours.length > 0 && (
          <div className="flex flex-wrap items-center gap-3 border-t border-slate-200 px-4 py-2.5">
            <span className="whitespace-nowrap text-sm text-slate-600">Observation{observation ? `, ${utcText(observation)}` : ""}</span>
            <input type="range" min={0} max={hours.length - 1} value={Math.max(0, hours.indexOf(h))} aria-label="Hours after the observation"
              onChange={(e) => setH(hours[Number(e.target.value)])} className="min-w-0 flex-1 accent-amber-600" />
            <output className="min-w-[7rem] whitespace-nowrap text-right text-sm font-semibold text-slate-800" data-testid="movement-time">+{h} h of {f.hours} h</output>
          </div>
        )}
      </div>
      <Panel title="Possible future movement">
        {f.status !== "AVAILABLE" ? (
          <p className="text-sm text-slate-700">Not available: the supplied wind and current data do not extend far enough after the observation, and ATLAS does not extrapolate missing data. The origin results are not affected.</p>
        ) : (
          <>
            <p className="text-sm font-medium text-slate-900">Where the observed slick could drift after the observation, over {f.hours} hours, under the supplied wind and currents.</p>
            <p className="mt-2 text-sm text-slate-700">This is separate from the Possible origin view, which looks backwards in time. The outline holds half of the simulated oil; the dashed outline 90%.</p>
            <p className="mt-2 text-sm text-slate-500">A retrospective model simulation, not a validated operational forecast. It does not include weathering and is not used in the vessel results.</p>
          </>
        )}
      </Panel>
    </div>
  );
}
