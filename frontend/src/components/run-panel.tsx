"use client";

import { useEffect, useState } from "react";

import { Badge, Button, Facts, Field, INPUT, Problem, Section, type Tone } from "@/components/ui";
import {
  api, ApiError, type Asset, type Case, type Job, type Methodology, type PreflightResult,
  type RunItem, type Slick,
} from "@/lib/api";
import { DECISION_TITLES, utc, words } from "@/lib/format";

export const JOB_TONE: Record<string, Tone> = {
  QUEUED: "neutral", RUNNING: "accent", SUCCEEDED: "good", FAILED: "bad", CANCELLED: "warn",
};
const POLL_MS = 1000;
const COUNTERS: Record<string, string> = {
  particles: "particles", members: "ensemble members", time_slices: "time slices",
  vessels: "vessels compared", shortlisted: "vessels forward tested", candidates: "candidates",
};

export function RunPanel({ current, assets, slick, methodology, runs, runId, onSelectRun, onRunsChanged, onRefused, collapsed = false }: {
  collapsed?: boolean;
  current: Case;
  assets: Asset[];
  slick: Slick | null;
  methodology: Methodology | null;
  runs: RunItem[];
  runId: string | null;
  onSelectRun: (id: string) => void;
  onRunsChanged: () => void;
  onRefused: (error: ApiError | null) => void;
}) {
  const [horizon, setHorizon] = useState(String(current.horizon_hours));
  const [seed, setSeed] = useState("1");
  const [forcingId, setForcingId] = useState("");
  const [preflight, setPreflight] = useState<PreflightResult["report"] | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const [job, setJob] = useState<Job | null>(null);
  const [now, setNow] = useState(0);

  const forcings = assets.filter((a) => a.kind === "forcing_nc");
  const forcing = forcings.find((a) => a.id === forcingId) ?? forcings.at(-1) ?? null;
  const selected = runs.find((r) => r.run_id === runId) ?? null;
  const active = selected && ["QUEUED", "RUNNING"].includes(selected.job.state) ? selected.job.id : null;
  // A poll answered late must not replace a finished state from the run list.
  const finished = !!selected && !active;
  const shown = job && job.run_id === runId && !finished ? job : (selected?.job ?? null);

  // Poll only the real job; when it ends, reload the run list so results load.
  useEffect(() => {
    if (!active) return;
    let stopped = false;
    let timer: number;
    const poll = async () => {
      try {
        const next = await api.job(active);
        if (stopped) return;
        setJob(next);
        setNow(Date.now());
        if (!["QUEUED", "RUNNING"].includes(next.state)) {
          onRunsChanged();
          return;
        }
      } catch (problem) {
        if (!stopped) setError(problem as ApiError);
      }
      if (!stopped) timer = window.setTimeout(poll, POLL_MS);
    };
    void poll();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
    };
  }, [active, onRunsChanged]);

  const attempt = async (work: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    onRefused(null);
    try {
      await work();
    } catch (problem) {
      setError(problem as ApiError);
      if ((problem as ApiError).code === "preflight_failed") onRefused(problem as ApiError);
    } finally {
      setBusy(false);
    }
  };

  const check = () =>
    attempt(async () => {
      if (!slick || !forcing || !methodology) return;
      const config = structuredClone(methodology.config);
      config.transport.horizon_hours = Number(horizon);
      const result = await api.preflight(current.id, {
        slick_id: slick.id, forcing_asset_id: forcing.id, config,
      });
      setPreflight(result.report);
    });

  const start = () =>
    attempt(async () => {
      if (!slick || !forcing) return;
      const accepted = await api.startRun(current.id, {
        slick_id: slick.id, forcing_asset_id: forcing.id,
        horizon_hours: Number(horizon), seed: Number(seed),
      });
      setJob(null);
      onSelectRun(accepted.run_id);
      onRunsChanged();
    });

  const elapsed = shown?.started_at
    ? ((shown.finished_at ? Date.parse(shown.finished_at) : now || Date.parse(shown.started_at)) -
        Date.parse(shown.started_at)) / 1000
    : null;

  // The backend admits a run only for an accepted observation; mirror that gate here (D127).
  const missing = [
    ...(slick?.review_status === "accepted" ? [] : ["an accepted observation"]),
    ...(forcings.length > 0 ? [] : ["environmental data"]),
    ...(assets.some((a) => a.kind === "ais_csv") ? [] : ["vessel (AIS) reports"]),
  ];

  return (
    <>
      <Section defaultOpen={!collapsed} title="Check supporting data and investigate" testid="run-panel"
        hint="Check that the environmental data cover the whole drift domain, then start the backtracking investigation.">
        <div className="space-y-2">
          <ul aria-label="Readiness" data-testid="readiness" className="grid grid-cols-2 gap-1 text-xs">
            {([
              ["Observation accepted", slick?.review_status === "accepted"],
              ["Environmental data", forcings.length > 0],
              ["AIS reports", assets.some((a) => a.kind === "ais_csv")],
              ["Coverage checked", preflight?.passed === true],
            ] as const).map(([label, ok]) => (
              <li key={label} className="relative flex items-center gap-1.5">
                <span aria-hidden className={`h-2 w-2 rounded-full ${ok ? "bg-emerald-400" : "bg-slate-300"}`} />
                <span className={ok ? "text-slate-800" : "text-slate-500"}>{label}</span>
                <span className="sr-only">{ok ? "ready" : "not ready"}</span>
              </li>
            ))}
          </ul>
          <Field label="Environmental dataset">
            <select className={INPUT} value={forcing?.id ?? ""} onChange={(e) => { setForcingId(e.target.value); setPreflight(null); }}>
              {!forcings.length && <option value="">none attached</option>}
              {forcings.map((a) => (
                <option key={a.id} value={a.id}>{a.product_id} ({a.sha256.slice(0, 8)})</option>
              ))}
            </select>
          </Field>
          <div className="grid grid-cols-2 gap-2">
            <Field label={`Horizon, h (≤ ${current.horizon_hours})`}>
              <input type="number" min={1} max={current.horizon_hours} step={1} className={INPUT}
                value={horizon} onChange={(e) => { setHorizon(e.target.value); setPreflight(null); }} />
            </Field>
            <Field label="Random seed">
              <input type="number" min={0} step={1} className={INPUT} value={seed}
                onChange={(e) => setSeed(e.target.value)} />
            </Field>
          </div>
          {methodology && (
            <details className="rounded border border-slate-200 px-2 py-1 text-xs">
              <summary className="cursor-pointer text-slate-500">
                Scientific configuration (fixed: {methodology.methodology_id})
              </summary>
              <pre className="mt-1 max-h-40 overflow-auto text-xs text-slate-500">
                {JSON.stringify(methodology.config, null, 1)}
              </pre>
            </details>
          )}
          <div className="flex flex-wrap gap-2">
            <Button onClick={() => void check()} disabled={busy || !slick || !forcing}>Check coverage</Button>
            <Button primary onClick={() => void start()} disabled={busy || missing.length > 0}
              data-testid="start-investigation">
              Start investigation
            </Button>
          </div>
          {missing.length > 0 && (
            <p data-testid="start-blocked-reason" className="text-xs text-slate-500">
              Start is available once these are ready: {missing.join(", ")}. Coverage is checked
              again automatically when the investigation starts.
            </p>
          )}
          {preflight && (
            <div role="status" data-testid="preflight" className="rounded border border-slate-200 px-2 py-1 text-xs">
              <p className={preflight.passed ? "text-emerald-700" : "text-red-700"}>
                Preflight {preflight.passed ? "passed" : "failed"}
              </p>
              <p className="text-slate-500">
                Buffer {(preflight.buffer_m / 1000).toFixed(1)} km · cadence {preflight.native_cadence_s / 3600} h
              </p>
              {preflight.failures.map((f) => (
                <p key={f.code} className="text-red-700">{f.code}: {f.message}</p>
              ))}
            </div>
          )}
          {error && <Problem error={error} />}
        </div>
      </Section>

      {shown && (
        <Section title="Job" testid="job-panel"
          aside={<Badge tone={JOB_TONE[shown.state]} testid="job-state">{shown.state}</Badge>}>
          <Facts rows={[
            ["Stage", shown.stage ? words(shown.stage) : "waiting for a worker"],
            ["Elapsed", elapsed === null ? "not started" : `${elapsed.toFixed(1)} s`],
            ...Object.entries(shown.counters ?? {}).map(
              ([key, value]) => [COUNTERS[key] ?? key, value] as [string, number]),
          ]} />
          {shown.error_code && (
            <div className="mt-2">
              <Problem error={{ message: `${shown.error_code}: ${shown.error_message ?? ""}` }} />
            </div>
          )}
          {["QUEUED", "RUNNING"].includes(shown.state) && (
            <Button className="mt-2" disabled={shown.cancel_requested}
              onClick={() => void attempt(async () => { setJob(await api.cancel(shown.id)); onRunsChanged(); })}>
              {shown.cancel_requested ? "Cancellation requested…" : "Cancel job"}
            </Button>
          )}
        </Section>
      )}

      <Section title={`Previous runs (${runs.length})`} testid="runs-panel">
        {!runs.length && <p className="text-xs text-slate-500">No runs for this case.</p>}
        <ul className="space-y-1">
          {runs.map((item) => (
            <li key={item.run_id}>
              <button type="button" onClick={() => onSelectRun(item.run_id)}
                aria-current={item.run_id === runId}
                className={`w-full rounded border px-2 py-1 text-left text-xs ${
                  item.run_id === runId ? "border-sky-400 bg-slate-50" : "border-slate-200 hover:border-slate-400"
                }`}>
                <span className="flex items-center justify-between gap-2">
                  <span className="tabular-nums">{utc(item.created_at)}</span>
                  <Badge tone={JOB_TONE[item.job.state]}>{item.job.state}</Badge>
                </span>
                <span className="text-slate-500">
                  {item.horizon_hours} h · seed {item.seed}
                  {item.decision && ` · ${DECISION_TITLES[item.decision.state]}`}
                </span>
              </button>
            </li>
          ))}
        </ul>
      </Section>
    </>
  );
}
