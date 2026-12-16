import { decisionText } from "@/lib/cases";
import { Badge, Facts, Section, type Tone } from "@/components/ui";
import type { ApiError, DecisionDetail, Sensitivity, Validation } from "@/lib/api";
import { DECISION_TITLES, REASONS, utc, words } from "@/lib/format";

const TONE: Record<string, Tone> = {
  BLOCKED: "bad", UNKNOWN_SOURCE: "neutral", AMBIGUOUS: "warn", SUPPORTED_LEADS: "warn",
};

export function ValidationBlock({ validation, detailed }: {
  validation: Validation;
  detailed?: boolean;
}) {
  return (
    <div data-testid="validation" className="rounded border border-red-200 bg-red-50 px-2 py-1.5 text-xs">
      <p className="font-semibold text-red-800">
        ⚠ Scientific validation: {words(validation.scientific_validation).toUpperCase()} · MVP
        acceptance: {words(validation.mvp_acceptance).toUpperCase()}
      </p>
      <p className="mt-0.5 text-red-700">
        {validation.failed_criteria.length
          ? `Failed criteria: ${validation.failed_criteria.join(", ")}`
          : "This result's methodology has not been assessed."}
      </p>
      {detailed && (
        <ul className="mt-1 list-disc space-y-0.5 pl-4 text-slate-700">
          {validation.limitations.map((item) => <li key={item.code}>{item.statement}</li>)}
        </ul>
      )}
    </div>
  );
}

export function DecisionPanel({ detail, sensitivity, refused, counts }: {
  detail: DecisionDetail | null;
  sensitivity: Sensitivity | null;
  refused: ApiError | null;
  counts?: { assessed: number; tested: number } | null;
}) {
  if (refused) {
    return (
      <Section title="Result" testid="decision-panel"
        aside={<Badge tone="bad" testid="decision-state">Blocked</Badge>}>
        <p className="text-xs">
          Refused before execution: {REASONS.INVALID_FORCING} No run was created.
        </p>
        <ul className="mt-1 space-y-0.5 text-xs text-red-700">
          {refused.details.map((d) => <li key={d.field}>{d.field}: {d.message}</li>)}
        </ul>
      </Section>
    );
  }
  if (!detail?.decision) {
    return (
      <Section title="Result" testid="decision-panel">
        <p className="text-xs text-slate-500">No decision: select a completed run.</p>
      </Section>
    );
  }
  const { decision } = detail;
  return (
    <>
      <Section title="Result" testid="decision-panel"
        aside={<span className="text-xs text-slate-500">{utc(detail.decided_at)}</span>}>
        <p data-testid="decision-state" data-state={decision.state} className="text-base font-semibold">
          <Badge tone={TONE[decision.state]}>{decision.state}</Badge>{" "}
          {DECISION_TITLES[decision.state]}
        </p>
        <p data-testid="decision-plain" className="mt-1 text-sm text-slate-800">{decisionText(decision.state)}.</p>
        {counts && (
          <div data-testid="decision-summary" className="mt-2 rounded-md border border-slate-200 bg-slate-50 p-2 text-xs text-slate-700">
            <p className="mb-1 font-semibold text-slate-800">What ATLAS did</p>
            <p>
              Traced the slick back in time to possible origin areas, checked {counts.assessed} vessels
              with recorded positions, and simulated {counts.tested} of them as possible sources.
            </p>
            <p className="mt-1 text-slate-500">
              {decision.state === "UNKNOWN_SOURCE" && "None of them matched well enough to be singled out. This is a valid result: the source may be a vessel without AIS, another vessel, or not a vessel at all."}
              {decision.state === "AMBIGUOUS" && "Several vessels match about equally well, so none can be singled out."}
              {decision.state === "SUPPORTED_LEADS" && "One vessel matched better than the others. It is an unverified lead for expert follow-up, not proof."}
              {decision.state === "BLOCKED" && "The investigation could not test vessels because supporting data were incomplete."}
            </p>
          </div>
        )}
        {decision.state === "SUPPORTED_LEADS" && (
          <div data-testid="experimental" className="mt-2 rounded border border-amber-300 bg-amber-50 px-2 py-1.5 text-xs font-medium text-amber-800">
            <p className="font-semibold">{detail.presentation.lead_label}</p>
            <p>{detail.presentation.notice}</p>
            <p className="mt-1 font-mono">Unverified candidate leads: {detail.presentation.unverified_candidate_leads.join(", ")}</p>
          </div>
        )}
        <ul className="mt-2 space-y-1 text-xs">
          {decision.reason_codes.map((code) => (
            <li key={code}>
              <span className="font-mono text-xs text-sky-700">{code}</span>
              <span className="block text-slate-700">{REASONS[code] ?? words(code)}</span>
            </li>
          ))}
        </ul>
        <div className="mt-2">
          <Facts rows={[
            ["Degraded evidence", decision.degraded ? "yes" : "no"],
            ["Rank flips", detail.rank_flip === null ? "—" : detail.rank_flip ? "yes" : "no"],
            ["Eligibility instability", detail.eligibility_instability === null ? "—" : detail.eligibility_instability ? "yes" : "no"],
            ["Plausible, untested", detail.plausible_untested.join(", ") || "none"],
            ["Unknown source", "always possible"],
          ]} />
        </div>
      </Section>
      <Section title={`Method validation: ${detail.validation.scientific_validation}`} defaultOpen={false}
        testid="validation-section"
        hint="This method has not passed its own validation tests. Expand for the failed criteria and known limitations.">
        <ValidationBlock validation={detail.validation} detailed />
      </Section>
      {!!sensitivity?.final?.sensitivity.length && (
        <Section title="How stable is the result (sensitivity)" testid="sensitivity">
          <table className="w-full text-xs">
            <thead className="text-left text-slate-500">
              <tr><th className="pr-2 font-normal">Tolerance</th><th className="pr-2 font-normal" title="Weights of track match (R0) and source test (F)">Weights track / source</th><th className="font-normal" title="Order by overall compatibility R">Order by overall score</th></tr>
            </thead>
            <tbody>
              {sensitivity.final.sensitivity.map((row, i) => (
                <tr key={i} className="border-t border-slate-200">
                  <td>{row.tolerance.replace("tolerance_", "")}</td>
                  <td className="pr-2 tabular-nums">{row.weight_r0} / {row.weight_f}</td>
                  <td className="font-mono">{row.order.join(" › ") || "none eligible"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Section>
      )}
    </>
  );
}
