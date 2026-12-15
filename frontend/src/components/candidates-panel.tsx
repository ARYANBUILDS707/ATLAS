import { Series } from "@/components/charts";
import { Badge, Facts, Section } from "@/components/ui";
import type { Candidate, CandidateDetail, Hypothesis } from "@/lib/api";
import { clock, percent, score, utc, words } from "@/lib/format";

export function hypothesisKey(h: Hypothesis) {
  return `${h.hypothesis.bin_order}-${h.hypothesis.shape}`;
}

export function CandidatesPanel({ candidates, selected, detail, hypotheses, shownHypothesis, time, onSelect, onHypothesis, onTime }: {
  candidates: Candidate[] | null;
  selected: Candidate | null;
  detail: CandidateDetail | null;
  hypotheses: Hypothesis[];
  shownHypothesis: string | null;
  time: string | null;
  onSelect: (vesselId: string) => void;
  onHypothesis: (key: string) => void;
  onTime: (time: string) => void;
}) {
  if (!candidates) {
    return (
      <Section title="Candidate evidence" testid="candidates-panel">
        <p className="text-xs text-muted">No candidates: select a completed run.</p>
      </Section>
    );
  }
  const observed = detail?.samples.filter((s) => s.status === "OBSERVED").length;
  const interpolated = detail?.samples.filter((s) => s.status === "INTERPOLATED").length;
  return (
    <>
      <Section title={`Candidates (${candidates.length})`} testid="candidates-panel">
        {!candidates.length && (
          <p className="text-xs text-muted">No recorded vessel had a report in the search domain.</p>
        )}
        <div className="max-h-64 overflow-auto">
          <table className="w-full text-[11px] tabular-nums">
            <thead className="sticky top-0 bg-panel text-left text-muted">
              <tr>
                <th className="font-normal">Vessel</th><th className="font-normal">R0</th>
                <th className="font-normal">F</th><th className="font-normal">R</th>
                <th className="font-normal">Peak</th><th className="font-normal">Status</th>
              </tr>
            </thead>
            <tbody>
              {candidates.map((c) => (
                <tr key={c.id} data-testid="candidate-row" aria-selected={selected?.id === c.id}
                  onClick={() => onSelect(c.vessel_id)}
                  className={`cursor-pointer border-t border-line ${selected?.id === c.id ? "bg-panel-2" : "hover:bg-panel-2/60"}`}>
                  <td>
                    <button type="button" className="py-1 font-mono underline-offset-2 hover:underline">
                      {c.vessel_id}
                    </button>
                  </td>
                  <td>{score(c.preliminary_score)}</td>
                  <td>{score(c.forward_median_iou)}</td>
                  <td>{score(c.final_score)}</td>
                  <td>{clock(c.peak_time)}</td>
                  <td>{c.selection === "SHORTLISTED" ? "tested" : words(c.selection ?? "excluded")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="mt-1 text-[10px] text-muted">
          Compatibility indices, not probabilities. — means unavailable, not zero. R is shown for tested vessels only.
        </p>
      </Section>

      {selected && (
        <Section title={`Vessel ${selected.vessel_id}`} testid="candidate-detail">
          <Facts rows={[
            ["L (peak fit)", score(selected.peak_fit)],
            ["S (local support)", `${score(selected.support_fit)}${selected.isolated ? " · isolated" : ""}`],
            ["R0 = 0.75 L + 0.25 S", score(selected.preliminary_score)],
            ["F (median IoU)", score(selected.forward_median_iou)],
            ["R = 0.6 R0 + 0.4 F", score(selected.final_score)],
            ["Peak compatible time", utc(selected.peak_time)],
            ["Local AIS coverage", percent(selected.local_coverage)],
            ["Global AIS coverage", percent(selected.global_coverage)],
            ["Scored times: reported / interpolated", detail ? `${observed} / ${interpolated}` : "…"],
            ["Usable origin bins", `${selected.eligible_bins ?? "—"} of ${selected.total_bins ?? "—"}`],
            ["Excluded because", selected.exclusions.map(words).join(", ") || "not excluded"],
          ]} />
          <p className="mt-2 text-[11px] text-muted">Anomalies (context only, never scored)</p>
          <ul className="max-h-24 overflow-auto text-[11px]">
            {selected.anomalies.map((a, i) => (
              <li key={i}>
                <Badge tone="warn">{words(a.type)}</Badge> {clock(a.start)}–{clock(a.end)}
              </li>
            ))}
            {!selected.anomalies.length && <li className="text-slate-400">none recorded</li>}
          </ul>
          {detail && (
            <div className="mt-2">
              <Series label="Compatibility f(t)" marker={time ?? undefined} onPick={onTime}
                points={detail.fit_series.map(([t, v]) => ({ time: t, value: v, note: "no position or origin support" }))} />
            </div>
          )}
        </Section>
      )}

      {selected && (
        <Section title="Forward hypotheses" testid="forward-panel">
          {!hypotheses.length && (
            <p className="text-xs text-muted">This vessel was not forward tested.</p>
          )}
          {!!hypotheses.length && (
            <>
              {selected.forward_summary && (
                <p className="mb-1 text-xs">
                  IoU median <b>{score(selected.forward_summary.median_iou)}</b>, best{" "}
                  {score(selected.forward_summary.best_iou)}, range{" "}
                  {score(selected.forward_summary.min_iou)}–{score(selected.forward_summary.best_iou)};{" "}
                  {selected.forward_summary.valid} of {selected.forward_summary.scheduled} valid
                </p>
              )}
              <table className="w-full text-[11px] tabular-nums">
                <thead className="text-left text-muted">
                  <tr>
                    <th className="font-normal">Release</th><th className="font-normal">IoU</th>
                    <th className="font-normal">Surv.</th><th className="font-normal">Centroid</th>
                    <th className="font-normal">Cover</th>
                  </tr>
                </thead>
                <tbody>
                  {hypotheses.map((h) => (
                    <tr key={hypothesisKey(h)} data-testid="hypothesis-row" title={h.reason ?? undefined}
                      onClick={() => onHypothesis(hypothesisKey(h))}
                      aria-selected={shownHypothesis === hypothesisKey(h)}
                      className={`cursor-pointer border-t border-line ${shownHypothesis === hypothesisKey(h) ? "bg-panel-2" : ""}`}>
                      <td>
                        <button type="button" className="py-0.5 text-left hover:underline">
                          {h.hypothesis.shape} {clock(h.hypothesis.bin_time)}{h.hypothesis.best ? " ★" : ""}
                        </button>
                      </td>
                      <td>{h.status === "VALID" ? score(h.iou) : h.status.toLowerCase()}</td>
                      <td>{percent(h.survival)}{h.degraded ? " ⚠" : ""}</td>
                      <td>{h.centroid_error_m === null ? "—" : `${(h.centroid_error_m / 1000).toFixed(1)} km`}</td>
                      <td>{percent(h.observed_coverage)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="mt-1 text-[10px] text-muted">
                ★ best hypothesis. Forward consistency reuses the backtracking model: it is not
                independent verification.
              </p>
            </>
          )}
        </Section>
      )}
    </>
  );
}
