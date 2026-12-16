"use client";

import { type ReactNode, useEffect, useRef, useState } from "react";

import { HBars } from "@/components/research/viz";
import {
  api, type AttributionEvaluation, type CapabilityRecord, type CheckState, type DetectionEvaluation, type EvaluationSummary,
  fetchSystemStatus, type Methodology, type SystemStatus,
} from "@/lib/api";

const TONE = {
  bad: "border-red-200 bg-red-50 text-red-800",
  warn: "border-amber-200 bg-amber-50 text-amber-900",
  ok: "border-emerald-200 bg-emerald-50 text-emerald-800",
  none: "border-slate-200 bg-slate-50 text-slate-600",
} as const;
type Tone = keyof typeof TONE;

const toneOf = (status: string): Tone =>
  status === "PARTIAL" ? "warn" : /FAIL|NOT.MET/.test(status) ? "bad" : /PASS|MET|VALID/.test(status) ? "ok" : "none";

const STATE_TEXT: Record<"backend" | "database", Record<CheckState, string>> = {
  backend: { loading: "Checking…", ok: "Connected", error: "Unreachable", unknown: "Unknown" },
  database: { loading: "Checking…", ok: "Ready", error: "Not ready", unknown: "Unknown" },
};
const STATE_DOT: Record<CheckState, string> = {
  loading: "bg-slate-400 animate-pulse", ok: "bg-emerald-500", error: "bg-red-500", unknown: "bg-amber-400",
};

function Tick({ label }: { label: string }) {
  return (
    <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-1.5 py-0.5 text-[11px] font-medium text-emerald-800 ring-1 ring-emerald-200">
      <svg aria-hidden viewBox="0 0 12 12" className="h-2.5 w-2.5" fill="none" stroke="currentColor" strokeWidth="2"><path d="M2 6.500l2.500 2.500L10 3.500" /></svg>
      {label}
    </span>
  );
}

function Pill({ tone, children }: { tone: Tone; children: ReactNode }) {
  return <span className={`whitespace-nowrap rounded-full border px-1.5 py-0.5 text-[11px] font-semibold ${TONE[tone]}`}>{children}</span>;
}

function Group({ title, hint, children }: { title: string; hint?: string; children: ReactNode }) {
  return (
    <section className="space-y-2">
      <div>
        <h3 className="font-display text-[13px] font-semibold uppercase tracking-wide text-slate-500">{title}</h3>
        {hint && <p className="text-xs text-slate-500">{hint}</p>}
      </div>
      {children}
    </section>
  );
}

function Fold({ title, testid, children }: { title: string; testid: string; children: ReactNode }) {
  return (
    <details data-testid={testid} className="group rounded-lg border border-slate-200 bg-white">
      <summary className="flex cursor-pointer list-none items-center justify-between px-3 py-2 text-[13px] font-medium text-slate-800">
        {title}<span aria-hidden className="text-slate-400 transition-transform group-open:rotate-90">›</span>
      </summary>
      <div className="border-t border-slate-100 px-3 py-2 text-xs text-slate-600">{children}</div>
    </details>
  );
}

const pct = (v: number | null | undefined) => (v === null || v === undefined ? "–" : `${Math.round(v * 100)}%`);
const rateText = (r: { count: number; of: number } | null | undefined) => (r ? `${r.count}/${r.of}` : "–");

/** The default detector's row on each recorded dataset: the figure a user would actually experience. */
const defaultRow = (set: DetectionEvaluation) => set.rows.find((r) => r.detector.startsWith("Classical dark-region")) ?? set.rows[0];

function HealthCard({ id, name, state }: { id: "backend" | "database"; name: string; state: CheckState }) {
  return (
    <div data-testid={`health-${id}`} data-state={state} className="flex items-center gap-2.5 rounded-lg border border-slate-200 bg-white px-3 py-2">
      <span aria-hidden className={`h-3 w-3 rounded-full ${STATE_DOT[state]}`} />
      <div className="leading-tight">
        <p className="text-xs text-slate-500">{name}</p>
        <p className="text-sm font-semibold text-slate-900">{STATE_TEXT[id][state]}</p>
      </div>
    </div>
  );
}

function Capability({ name, note, validated, tone, built, tested, files }: {
  name: string; note: string; validated: string; tone: Tone; built: boolean | null; tested: boolean | null; files: string;
}) {
  const mark = (ok: boolean | null, label: string) => ok === null
    ? <span className="rounded-full bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-500 ring-1 ring-slate-200">{label} unknown</span>
    : ok ? <Tick label={label} />
      : <span className="rounded-full bg-red-50 px-1.5 py-0.5 text-[11px] font-medium text-red-800 ring-1 ring-red-200">{label} failing</span>;
  return (
    <li data-testid="capability-row" title={files} className="px-3 py-2">
      <p className="text-[13px] font-medium text-slate-900">{name}</p>
      <p className="text-xs text-slate-500">{note}</p>
      <div className="mt-1 flex flex-wrap items-center gap-1">
        {mark(built, "Built")}{mark(tested, "Tested")}
        <Pill tone={tone}>{validated}</Pill>
      </div>
    </li>
  );
}

function Metric({ label, value, sub, tone = "none" }: { label: string; value: string; sub: string; tone?: Tone }) {
  return (
    <div className={`rounded-lg border px-2.5 py-2 ${TONE[tone]}`}>
      <p className="text-[11px] font-medium opacity-80">{label}</p>
      <p className="font-display text-xl font-bold leading-tight">{value}</p>
      <p className="text-[11px] opacity-80">{sub}</p>
    </div>
  );
}

function Evaluation({ summary }: { summary: EvaluationSummary }) {
  const seeds = Object.entries(summary.sensitivity?.totals ?? {}).filter(([k]) => k.startsWith("seed_"));
  return (
    <div className="space-y-4" data-testid="status-evaluation">
      {summary.attribution.map((set) => {
        const atlas = set.ranking?.ATLAS;
        return (
          <div key={set.name} data-testid="eval-attribution" className="rounded-lg border border-slate-200 bg-white p-3">
            <div className="mb-2 flex flex-wrap items-center justify-between gap-1">
              <p className="text-[13px] font-semibold text-slate-900">Source attribution</p>
              <Pill tone="none">Synthetic, held out</Pill>
            </div>
            <p className="mb-2 text-xs text-slate-500">{set.name}</p>
            {atlas ? (
              <div className="grid grid-cols-3 gap-2">
                <Metric label="Recall@1" value={pct(atlas.recall_at_1.rate)} sub={`${rateText(atlas.recall_at_1)} cases`} tone={atlas.recall_at_1.rate && atlas.recall_at_1.rate >= 0.5 ? "warn" : "bad"} />
                <Metric label="Recall@3" value={pct(atlas.recall_at_3.rate)} sub={`${rateText(atlas.recall_at_3)} cases`} tone="warn" />
                <Metric label="False supported leads" value={rateText(set.false_supported_lead)} sub={`of ${set.cases ?? "–"} cases`} tone={set.false_supported_lead?.count ? "bad" : "none"} />
              </div>
            ) : <p className="text-xs text-slate-500">No ranking record for this set.</p>}
          </div>
        );
      })}
      <p className="text-xs text-slate-500">
        Recall@1 and Recall@3: share of cases where the true source was ranked first, or in the top three. A false supported lead names a vessel that is not the source.
        The two sets use different cases and method versions, so they are not combined.
      </p>

      <div data-testid="eval-detection" className="rounded-lg border border-slate-200 bg-white p-3">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-1">
          <p className="text-[13px] font-semibold text-slate-900">Oil slick detection</p>
          <Pill tone="none">Real SAR tiles, default detector</Pill>
        </div>
        <div className="space-y-3">
          {summary.detection.map((set) => {
            const row = defaultRow(set);
            if (!row) return null;
            if (set.labelled_oil_pixels === 0) {
              const fp = row.lookalike_false_positive_fraction;
              return (
                <div key={set.dataset} data-testid="eval-detection-lookalike" className="rounded-md bg-slate-50 p-2">
                  <p className="mb-1 text-xs font-medium text-slate-700">{set.dataset} <span className="font-normal text-slate-400">· {set.samples} tiles</span></p>
                  <HBars wide rows={[{ key: "fp", label: "Look-alike false alarms", value: fp, tone: "#e11d48", text: pct(fp) }]} />
                  <p className="mt-1 text-xs text-slate-600">
                    Look-alike test only: the scored pixels contain no labelled oil, so IoU, precision and recall are undefined here (the recorded 0.00 is not a segmentation score).
                    The bar is the share of look-alike pixels wrongly marked as oil; lower is better.
                  </p>
                </div>
              );
            }
            return (
              <div key={set.dataset} data-testid="eval-detection-set">
                <p className="mb-1 text-xs font-medium text-slate-700">{set.dataset} <span className="font-normal text-slate-400">· {set.samples} tiles</span></p>
                <HBars wide rows={[
                  { key: "iou", label: "IoU", value: row.iou, tone: "#0b2a4a", text: row.iou === null ? "–" : row.iou.toFixed(2) },
                  { key: "p", label: "Precision", value: row.precision, tone: "#0e7490", text: row.precision === null ? "–" : row.precision.toFixed(2) },
                  { key: "r", label: "Recall", value: row.recall, tone: "#c98500", text: row.recall === null ? "–" : row.recall.toFixed(2) },
                ]} />
              </div>
            );
          })}
        </div>
        <p className="mt-2 text-xs text-slate-500">Datasets are scored separately and never averaged. Segmentation scores use tiles that contain oil; look-alike false alarms are a different measurement.</p>
      </div>

      <div data-testid="eval-seed" className="rounded-lg border border-slate-200 bg-white p-3">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-1">
          <p className="text-[13px] font-semibold text-slate-900">Random seed sensitivity</p>
          <Pill tone="none">Development cases</Pill>
        </div>
        {seeds.length ? (
          <HBars wide rows={seeds.map(([k, t]) => ({
            key: k, label: `Seed ${k.replace("seed_", "")} vs baseline`, value: t.cases ? t.decision_changed / t.cases : null,
            tone: "#e11d48", text: `${t.decision_changed}/${t.cases}`,
          }))} />
        ) : <p className="text-xs text-slate-500">No seed record is available.</p>}
        <p className="mt-2 text-xs text-slate-500">Cases whose final decision changed when only the random seed changed. A stable method would show none.</p>
      </div>
    </div>
  );
}

function DetailedResults({ summary }: { summary: EvaluationSummary }) {
  const attribution = (a: AttributionEvaluation) => (
    <tr key={a.name} className="border-t border-slate-100 align-top">
      <td className="py-1 pr-2 font-medium text-slate-700">{a.name}</td>
      <td className="py-1 pr-2">{a.cases ?? "–"}</td>
      <td className="py-1 pr-2">{rateText(a.false_supported_lead)}</td>
      <td className="py-1 pr-2">{rateText(a.correct_supported_lead)}</td>
      <td className="py-1">{rateText(a.abstention_rate)}</td>
    </tr>
  );
  return (
    <div className="space-y-3">
      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs">
          <caption className="pb-1 text-left font-medium text-slate-700">Attribution (synthetic; sets are not combined)</caption>
          <thead className="text-slate-500"><tr><th className="pr-2">Set</th><th className="pr-2">Cases</th><th className="pr-2">False leads</th><th className="pr-2">Correct leads</th><th>Abstained</th></tr></thead>
          <tbody>{summary.attribution.map(attribution)}</tbody>
        </table>
      </div>
      {summary.detection.map((set) => (
        <div key={set.dataset} className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <caption className="pb-1 text-left font-medium text-slate-700">{set.dataset} ({set.licence})</caption>
            <thead className="text-slate-500"><tr><th className="pr-2">Detector</th><th className="pr-2">IoU</th><th className="pr-2">Prec.</th><th className="pr-2">Recall</th><th>Dice</th></tr></thead>
            <tbody>
              {set.rows.map((r) => (
                <tr key={r.detector} className="border-t border-slate-100">
                  <td className="py-1 pr-2 text-slate-700">{r.detector}</td>
                  {[r.iou, r.precision, r.recall, r.dice].map((v, i) => (
                    <td key={i} className="py-1 pr-2 tabular-nums">{set.labelled_oil_pixels === 0 || v === null ? "n/a" : v.toFixed(2)}</td>
                  ))}
                  {set.labelled_oil_pixels === 0 && <td className="py-1 tabular-nums">{pct(r.lookalike_false_positive_fraction)} look-alike FP</td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
      <p>More charts, failure examples and engineering tests are in Research mode, Scientific Evaluation.</p>
    </div>
  );
}

const SUITE_OK = (summary: EvaluationSummary, names: string[]) => {
  const recorded = summary.engineering_tests?.suites;
  if (!recorded) return null;
  return names.every((n) => { const r = recorded.find((x) => x.name === n); return !!r && r.passed > 0 && r.failed === 0; });
};

/** Built and Tested come from the versioned verification metadata, never from the interface. */
function capabilityRows(meta: CapabilityRecord | null, summary: EvaluationSummary | null, statuses: Record<string, string>) {
  return (meta?.capabilities ?? []).map((c) => {
    const status = c.validation.source ? statuses[c.validation.source] : null;
    return {
      key: c.id, name: c.name, note: c.summary,
      built: c.built.length > 0,
      tested: summary ? c.tests.length > 0 && SUITE_OK(summary, c.suites) : null,
      validated: status ? `Validation ${status}` : c.validation.label,
      tone: status ? toneOf(status) : ("none" as Tone),
      files: `Built: ${c.built.join(", ")}\nTests: ${c.tests.join(", ")}\nNot a validation: ${c.validation.reason}`,
    };
  });
}

/** System & Research Status panel. Health is operational; validation is scientific; the two are shown apart. */
export function StatusPanel({ research, onClose }: { research: boolean; onClose: () => void }) {
  const [health, setHealth] = useState<SystemStatus>({ backend: "loading", database: "loading", checkedAt: null });
  const [method, setMethod] = useState<Methodology | null>(null);
  const [summary, setSummary] = useState<EvaluationSummary | null>(null);
  const closeRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    let cancelled = false;
    let timer: number | undefined;
    const poll = async () => {
      const next = await fetchSystemStatus();
      if (cancelled) return;
      setHealth(next);
      timer = window.setTimeout(poll, 5000);
    };
    void poll();
    closeRef.current?.focus();
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, []);
  // Records load whenever the service is reachable and they are still missing, so a restart recovers them.
  const reachable = health.backend === "ok";
  useEffect(() => {
    if (!reachable) return;
    if (!method) api.methodology().then(setMethod).catch(() => undefined);
    if (!summary) api.evaluation().then(setSummary).catch(() => undefined);
  }, [reachable, method, summary]);

  const down = health.backend === "error";
  const v = method?.validation;
  const unavailable = down ? "Unavailable" : "…";
  const detection = summary?.detection_status ?? unavailable;
  const attribution = v?.scientific_validation ?? unavailable;
  const mvp = v ? v.mvp_acceptance.replaceAll("_", " ") : unavailable;
  const rows = capabilityRows(summary?.capabilities ?? null, summary, { detection, attribution });

  const evaluation = summary ? <Evaluation summary={summary} /> : (
    <p className="text-xs text-slate-500" data-testid="status-evaluation-empty">
      {down ? "Recorded results are unavailable while the service is unreachable. They reload automatically when it returns." : "Loading recorded results…"}
    </p>
  );

  return (
    <div role="dialog" aria-label="System and research status" data-testid="validation-details"
      className="fixed right-3 top-16 z-50 flex max-h-[calc(100dvh-5rem)] w-[min(460px,calc(100vw-1.5rem))] flex-col overflow-hidden rounded-2xl border border-slate-200 bg-slate-50 text-slate-800 shadow-2xl">
      <div className="flex items-center justify-between gap-2 border-b border-slate-200 bg-white px-4 py-3">
        <div>
          <h2 className="font-display text-base font-semibold text-slate-900">System &amp; Research Status</h2>
          <p className="text-xs text-slate-500">Research prototype. Results are leads for expert review, not proof.</p>
        </div>
        <button ref={closeRef} type="button" onClick={onClose} aria-label="Close" data-testid="status-close"
          className="rounded-md p-1.5 text-slate-500 hover:bg-slate-100">✕</button>
      </div>

      <div className="min-h-0 flex-1 space-y-5 overflow-y-auto p-4">
        <Group title="System health" hint="Is the software running? Live from the ATLAS service.">
          <div className="grid grid-cols-2 gap-2">
            <HealthCard id="backend" name="Backend" state={health.backend} />
            <HealthCard id="database" name="Database" state={health.database} />
          </div>
          {down && <p data-testid="health-notice" className="rounded-md bg-red-50 px-2 py-1 text-xs text-red-800">The ATLAS service cannot be reached. Start it and this panel recovers by itself.</p>}
          {health.backend === "ok" && health.database === "error" && <p data-testid="health-notice" className="rounded-md bg-amber-50 px-2 py-1 text-xs text-amber-900">The service is running but the database is not ready. Stored investigations are unavailable; recorded scientific results below are still shown.</p>}
        </Group>

        <Group title="Scientific validation" hint="Is it proven? These are evaluation results, not software errors.">
          <div className="grid grid-cols-3 gap-2" data-testid="validation-summary">
            {[["Detection validation", detection], ["Attribution validation", attribution], ["Scientific MVP acceptance", mvp]].map(([name, value]) => (
              <div key={name} className={`rounded-lg border px-2 py-2 ${TONE[toneOf(value)]}`}>
                <p className="text-[11px] font-medium leading-tight opacity-80">{name}</p>
                <p className="mt-0.5 font-display text-sm font-bold leading-tight">{value}</p>
              </div>
            ))}
          </div>
        </Group>

        <Group title="Capabilities" hint={summary?.capabilities
          ? `Built and Tested from verification metadata v${summary.capabilities.version} (${summary.capabilities.recorded_at}). Validated means scientifically measured.`
          : "Built and Tested come from the verification record, which is not loaded."}>
          {rows.length ? (
            <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200 bg-white" data-testid="capabilities">
              {rows.map(({ key, ...c }) => <Capability key={key} {...c} />)}
            </ul>
          ) : <p data-testid="capabilities-empty" className="rounded-lg border border-dashed border-slate-300 px-3 py-2 text-xs text-slate-500">{down ? "Verification record unavailable." : "Loading…"}</p>}
        </Group>

        <Group title="Scientific evaluation" hint="Each experiment uses its own data and method. They are not combined.">
          {research ? evaluation : (
            <details data-testid="status-evaluation-fold" className="group rounded-lg border border-slate-200 bg-white">
              <summary className="flex cursor-pointer list-none items-center justify-between px-3 py-2 text-[13px] font-medium text-slate-800">
                Metrics and charts<span aria-hidden className="text-slate-400 transition-transform group-open:rotate-90">›</span>
              </summary>
              <div className="border-t border-slate-100 p-3">{evaluation}</div>
            </details>
          )}
        </Group>

        <Group title="Details">
          <div className="space-y-2">
            <Fold title={`Failed acceptance criteria${v?.failed_criteria.length ? ` (${v.failed_criteria.length})` : ""}`} testid="status-failed-criteria">
              {v?.failed_criteria.length ? (
                <div className="flex flex-wrap gap-1.5">{v.failed_criteria.map((c) => <span key={c} className="rounded border border-red-200 bg-red-50 px-1.5 py-0.5 font-mono text-red-800">{c}</span>)}</div>
              ) : <p>{v ? "None recorded." : "Unavailable."}</p>}
              <p className="mt-2">Codes refer to the pre-registered acceptance criteria in the V3 specification. They are recorded as failed and are not changed here.</p>
            </Fold>
            <Fold title="Scientific limitations" testid="status-limitations">
              {v?.limitations.length ? <ul className="list-disc space-y-1 pl-4">{v.limitations.map((l) => <li key={l.code}>{l.statement}</li>)}</ul> : <p>{down ? "Unavailable." : "Loading…"}</p>}
              <p className="mt-2">Scores are compatibility indices, not probabilities. A supported lead is an unverified candidate lead.</p>
            </Fold>
            <Fold title="Methodology details" testid="status-methodology">
              <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
                <dt className="text-slate-500">Methodology</dt><dd className="break-all font-mono">{method?.methodology_id ?? "–"}</dd>
                <dt className="text-slate-500">Config hash</dt><dd className="break-all font-mono">{method?.config_sha256 ?? "–"}</dd>
                <dt className="text-slate-500">Lead label</dt><dd>{v?.supported_leads_label ?? "–"}</dd>
                {research && <><dt className="text-slate-500">Horizon</dt><dd>{method?.config.transport.horizon_hours ?? "–"} h</dd></>}
              </dl>
            </Fold>
            <Fold title="Verification metadata" testid="status-verification">
              {summary?.capabilities ? (
                <>
                  <p className="mb-1">Version {summary.capabilities.version}, recorded {summary.capabilities.recorded_at}. {summary.capabilities.note}</p>
                  <ul className="space-y-1.5">
                    {summary.capabilities.capabilities.map((c) => (
                      <li key={c.id}><span className="font-medium text-slate-700">{c.name}</span>
                        <br />Built: <span className="font-mono">{c.built.join(", ")}</span>
                        <br />Tests: <span className="font-mono">{c.tests.join(", ")}</span>
                        <br />Suites: {c.suites.join(", ")}</li>
                    ))}
                  </ul>
                  {summary.engineering_tests && <p className="mt-2">Suites recorded {summary.engineering_tests.recorded_at}: {summary.engineering_tests.suites.map((x) => `${x.name} ${x.passed} passed, ${x.failed} failed`).join("; ")}.</p>}
                </>
              ) : <p>Unavailable.</p>}
            </Fold>
            <Fold title="Detailed evaluation results" testid="status-detailed-results">
              {summary ? <DetailedResults summary={summary} /> : <p>{down ? "Unavailable." : "Loading…"}</p>}
            </Fold>
          </div>
        </Group>
      </div>
    </div>
  );
}
