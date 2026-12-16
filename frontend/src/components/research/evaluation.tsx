"use client";

import { type ReactNode, useEffect, useState } from "react";

import { GroupedBars, HBars } from "@/components/research/viz";
import { Badge, Block, EmptyState } from "@/components/ui";
import { api, type AttributionEvaluation, type DetectionEvaluation, type EvaluationSummary, type Rate, type Validation } from "@/lib/api";

const rate = (r: Rate | null | undefined) => (r ? `${r.count} of ${r.of}` : "–");
const METRICS = [
  { label: "IoU", color: "#0b2a4a" }, { label: "Precision", color: "#0e7490" },
  { label: "Recall", color: "#c98500" }, { label: "Dice", color: "#7c6fe0" },
];
const METHOD_NAMES: Record<string, string> = {
  ATLAS: "ATLAS (full method)", B1_nearest_at_observation: "B1 nearest vessel at observation",
  B2_historical_proximity: "B2 historical proximity", B3_deterministic: "B3 one deterministic path",
  B4_peak_only: "B4 peak match only", ablate_forward: "ATLAS without forward test", ablate_support: "ATLAS without local support",
};

function StatusCard({ name, status, detail, testid }: { name: string; status: string; detail: string; testid: string }) {
  const tone = status === "PARTIAL" ? "border-amber-200 bg-amber-50 text-amber-900" : "border-red-200 bg-red-50 text-red-900";
  return (
    <div data-testid={testid} className={`rounded-xl border p-3 ${tone}`}>
      <p className="text-xs font-semibold uppercase tracking-wide opacity-80">{name}</p>
      <p className="font-display text-2xl font-bold">{status}</p>
      <p className="mt-0.5 text-[13px] leading-snug">{detail}</p>
    </div>
  );
}

function DetectionChart({ set }: { set: DetectionEvaluation }) {
  const retro = set.protocol.startsWith("Retrospective");
  const lookalike = set.rows.filter((r) => r.lookalike_false_positive_fraction !== null);
  return (
    <div data-testid="detection-dataset" className="min-w-0 rounded-xl border border-slate-200 bg-white p-3">
      <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
        <h4 className="font-display text-sm font-semibold text-slate-900">{set.dataset}
          <span className="ml-2 font-sans text-xs font-normal text-slate-500">{set.samples} tiles · {set.licence}</span></h4>
        <Badge tone={retro ? "warn" : "accent"}>{retro ? "Retrospective" : "Independent sample"}</Badge>
      </div>
      {set.labelled_oil_pixels === 0 ? (
        <p className="py-4 text-center text-[13px] text-slate-500">These tiles contain no labelled oil in the scored pixels, so IoU, precision and recall are undefined (the recorded 0.00 is not a segmentation score). This set measures look-alike false alarms only.</p>
      ) : (
        <GroupedBars testid="detection-bars"
          groups={set.rows.map((r) => ({ label: r.detector.replace(/ \((default|experimental)\)/, "").replace("Physics-aware, ", "Physics, "), values: [r.iou, r.precision, r.recall, r.dice] }))}
          metrics={METRICS} />
      )}
      {!!lookalike.length && (
        <div className="mt-3 border-t border-slate-100 pt-2" data-testid="lookalike-bars">
          <p className="mb-1 text-xs font-medium text-slate-700">Look-alike pixels wrongly marked as oil (lower is better)</p>
          <HBars wide rows={lookalike.map((r) => ({ key: r.detector, label: r.detector.replace(/ \((default|experimental)\)/, ""), value: r.lookalike_false_positive_fraction, tone: "#e11d48", text: r.lookalike_false_positive_fraction === null ? undefined : `${(r.lookalike_false_positive_fraction * 100).toFixed(1)}%` }))} />
        </div>
      )}
      <p className="mt-2 text-[11px] leading-snug text-slate-500">{set.protocol}</p>
    </div>
  );
}

function AttributionChart({ set }: { set: AttributionEvaluation }) {
  const falseN = set.false_supported_lead?.count ?? 0, trueN = set.correct_supported_lead?.count ?? 0;
  const cases = set.cases ?? 0;
  const ranking = Object.entries(set.ranking).filter(([, v]) => v).map(([k, v]) => ({
    key: k, label: METHOD_NAMES[k] ?? k, value: v!.recall_at_1.rate, tone: k === "ATLAS" ? "#0b2a4a" : "#94a3b8",
    text: `${v!.recall_at_1.count}/${v!.recall_at_1.of}`,
  }));
  return (
    <div data-testid="attribution-set" className="min-w-0 rounded-xl border border-slate-200 bg-white p-3">
      <h4 className="font-display text-sm font-semibold text-slate-900">{set.name}</h4>
      <p className="mb-2 text-[11px] leading-snug text-slate-500">{set.protocol}</p>
      <p className="mb-1 text-xs font-medium text-slate-700">Supported leads among {cases} cases</p>
      <div data-testid="lead-bars">
        <HBars wide rows={[
          { key: "false", label: "False leads", value: cases ? falseN / cases : null, tone: "#e11d48", text: `${falseN} of ${cases}` },
          { key: "true", label: "Correct leads", value: cases ? trueN / cases : null, tone: "#16a34a", text: `${trueN} of ${cases}` },
        ]} />
      </div>
      <p className="mt-1 text-[11px] text-slate-500">Correct leads: {rate(set.correct_supported_lead)} cases with an identifiable source. Abstained (ambiguous or unknown): {rate(set.abstention_rate)}.</p>
      <p className="mb-1 mt-3 text-xs font-medium text-slate-700">True source ranked first, by method</p>
      <HBars wide testid="ranking-comparison" rows={ranking} />
      {!!set.failures?.length && (
        <div className="mt-3" data-testid="failure-examples">
          <p className="mb-1 text-xs font-medium text-slate-700">Failure examples: supported leads that were wrong</p>
          <ul className="space-y-1 text-[13px] text-slate-700">
            {set.failures.map((f) => (
              <li key={f.case} className="rounded-md bg-red-50 px-2 py-1">
                Case <span className="font-mono text-xs">{f.case.slice(0, 8)}</span>, family {f.family}: ATLAS named <span className="font-mono text-xs">{f.false_leads.join(", ")}</span> as a lead, but {f.source_present === false ? "no matching vessel source existed" : "that was not the true source"}.
              </li>
            ))}
          </ul>
        </div>
      )}
      <p className="mt-2 text-[11px] text-slate-400">Source: {set.source}</p>
    </div>
  );
}

export function ScientificEvaluation({ validation, evidence }: { validation: Validation | null; evidence: ReactNode }) {
  const [summary, setSummary] = useState<EvaluationSummary | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    api.evaluation().then(setSummary).catch(() => setFailed(true));
  }, []);

  const sens = summary?.sensitivity;
  return (
    <div className="space-y-4">
      <div data-testid="evaluation-status" className="grid gap-3 md:grid-cols-3">
        <StatusCard testid="status-detection" name="Detection validation" status={summary?.detection_status ?? "…"}
          detail="Labelled tiles only; clean-sea false alarms not measured." />
        <StatusCard testid="status-attribution" name="Attribution validation" status={validation?.scientific_validation ?? "…"}
          detail={validation?.failed_criteria.length ? `Failed criteria: ${validation.failed_criteria.join(", ")}.` : "Validation record unavailable."} />
        <StatusCard testid="status-mvp" name="Scientific MVP acceptance" status={(validation?.mvp_acceptance ?? "…").replaceAll("_", " ")}
          detail="Pre-registered acceptance criteria not met." />
      </div>
      {failed && <EmptyState title="Recorded evaluation results could not be loaded">Check that the ATLAS service is running.</EmptyState>}

      <section data-testid="detection-evaluation" aria-label="Detection accuracy">
        <h3 className="mb-2 font-display text-base font-semibold text-slate-900">Detection: how well each method found labelled oil</h3>
        <div className="grid gap-3 xl:grid-cols-2">
          {summary?.detection.map((set) => <DetectionChart key={set.dataset} set={set} />)}
        </div>
        <p className="mt-1 text-xs text-slate-500">Each chart is a separate dataset with its own protocol; the numbers are not combined. IoU = overlap ÷ union; precision = share of detected pixels that are oil; recall = share of oil found; Dice = 2 × overlap ÷ both areas.</p>
      </section>

      <section data-testid="attribution-evaluation" aria-label="Attribution benchmark">
        <h3 className="mb-2 font-display text-base font-semibold text-slate-900">Attribution: benchmark on synthetic cases with known sources</h3>
        <div className="grid gap-3 xl:grid-cols-2">
          {summary?.attribution.map((set) => <AttributionChart key={set.name} set={set} />)}
        </div>
        <p className="mt-1 text-xs text-slate-500">Synthetic data: these results do not show real-world accuracy. The two sets use different cases and are not combined.</p>
      </section>

      <div className="grid gap-3 lg:grid-cols-2">
        <Block title="How stable is the result? (sensitivity)" testid="evaluation-sensitivity">
          {sens ? (
            <>
              <p className="mb-2 text-xs text-slate-500">Share of {Object.values(sens.totals)[0]?.cases ?? "–"} development cases whose decision changed when one setting changed.</p>
              <HBars wide rows={Object.entries(sens.totals).map(([name, t]) => ({
                key: name, label: name.replaceAll("_", " "), value: t.cases ? t.decision_changed / t.cases : null,
                tone: name.startsWith("seed_") ? "#e11d48" : "#0e7490", text: `${t.decision_changed}/${t.cases}`,
              }))} />
            </>
          ) : <p className="text-[13px] text-slate-500">Not available.</p>}
        </Block>
        <Block title="Engineering tests (software checks, not accuracy)" testid="engineering-tests">
          {summary?.engineering_tests ? (
            <>
              <ul className="space-y-1 text-[13px]">
                {summary.engineering_tests.suites.map((suite) => (
                  <li key={suite.name} className="flex items-center justify-between gap-3">
                    <span className="text-slate-700">{suite.name}</span>
                    <span className="whitespace-nowrap font-medium tabular-nums text-slate-900">
                      {suite.passed} passed{suite.failed ? `, ${suite.failed} failed` : ""}{suite.skipped ? `, ${suite.skipped} skipped` : ""}
                    </span>
                  </li>
                ))}
              </ul>
              <p className="mt-2 text-[11px] text-slate-500">Recorded {summary.engineering_tests.recorded_at}. {summary.engineering_tests.note}</p>
            </>
          ) : <p className="text-[13px] text-slate-500">No engineering test record is stored.</p>}
        </Block>
      </div>

      <details data-testid="limitations" className="rounded-xl border border-slate-200 bg-white p-3">
        <summary className="cursor-pointer font-display text-sm font-semibold text-slate-900">Known limitations</summary>
        {validation ? (
          <ul className="mt-2 list-disc space-y-1 pl-5 text-[13px] text-slate-700">
            {validation.limitations.map((l) => <li key={l.code}>{l.statement}</li>)}
          </ul>
        ) : <p className="mt-2 text-[13px] text-slate-500">Loading…</p>}
      </details>

      {evidence}
    </div>
  );
}
