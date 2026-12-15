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
    <div data-testid="validation" className="rounded border border-red-900 bg-red-950/30 px-2 py-1.5 text-xs">
      <p className="font-semibold text-red-200">
        ⚠ Scientific validation: {words(validation.scientific_validation).toUpperCase()} · MVP
        acceptance: {words(validation.mvp_acceptance).toUpperCase()}
      </p>
      <p className="mt-0.5 text-red-300">
        {validation.failed_criteria.length
          ? `Failed criteria: ${validation.failed_criteria.join(", ")}`
          : "This result's methodology has not been assessed."}
      </p>
      {detailed && (
        <ul className="mt-1 list-disc space-y-0.5 pl-4 text-slate-300">
          {validation.limitations.map((item) => <li key={item.code}>{item.statement}</li>)}
        </ul>
      )}
    </div>
  );
}

export function DecisionPanel({ detail, sensitivity, refused }: {
  detail: DecisionDetail | null;
  sensitivity: Sensitivity | null;
  refused: ApiError | null;
}) {
  if (refused) {
    return (
      <Section title="Scientific decision" testid="decision-panel"
        aside={<Badge tone="bad" testid="decision-state">Blocked</Badge>}>
        <p className="text-xs">
          Refused before execution: {REASONS.INVALID_FORCING} No run was created.
        </p>
        <ul className="mt-1 space-y-0.5 text-xs text-red-300">
          {refused.details.map((d) => <li key={d.field}>{d.field}: {d.message}</li>)}
        </ul>
      </Section>
    );
  }
  if (!detail?.decision) {
    return (
      <Section title="Scientific decision" testid="decision-panel">
        <p className="text-xs text-muted">No decision: select a completed run.</p>
      </Section>
    );
  }
  const { decision } = detail;
  return (
    <>
      <Section title="Scientific decision" testid="decision-panel"
        aside={<span className="text-[11px] text-muted">{utc(detail.decided_at)}</span>}>
        <p data-testid="decision-state" data-state={decision.state} className="text-base font-semibold">
          <Badge tone={TONE[decision.state]}>{decision.state}</Badge>{" "}
          {DECISION_TITLES[decision.state]}
        </p>
        {decision.state === "SUPPORTED_LEADS" && (
          <div data-testid="experimental" className="mt-2 rounded border border-amber-700 bg-amber-950/40 px-2 py-1.5 text-xs font-medium text-amber-200">
            <p className="font-semibold">{detail.presentation.lead_label}</p>
            <p>{detail.presentation.notice}</p>
            <p className="mt-1 font-mono">Unverified candidate leads: {detail.presentation.unverified_candidate_leads.join(", ")}</p>
          </div>
        )}
        <ul className="mt-2 space-y-1 text-xs">
          {decision.reason_codes.map((code) => (
            <li key={code}>
              <span className="font-mono text-[11px] text-sky-300">{code}</span>
              <span className="block text-slate-300">{REASONS[code] ?? words(code)}</span>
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
      <Section title="Methodology validation">
        <ValidationBlock validation={detail.validation} detailed />
      </Section>
      {!!sensitivity?.final?.sensitivity.length && (
        <Section title="Sensitivity (tested candidates)" testid="sensitivity">
          <table className="w-full text-[11px]">
            <thead className="text-left text-muted">
              <tr><th className="pr-2 font-normal">Tolerance</th><th className="pr-2 font-normal">R0 / F</th><th className="font-normal">Order by R</th></tr>
            </thead>
            <tbody>
              {sensitivity.final.sensitivity.map((row, i) => (
                <tr key={i} className="border-t border-line">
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
