import { useEffect, useState } from "react";

import { Series } from "@/components/charts";
import { Badge, Facts, Section } from "@/components/ui";
import { api, type Candidate, type CandidateDetail, type Hypothesis, type VesselBehaviour } from "@/lib/api";
import { clock, percent, score, utc, words } from "@/lib/format";

export function hypothesisKey(h: Hypothesis) {
  return `${h.hypothesis.bin_order}-${h.hypothesis.shape}`;
}

/** Plain-language context from the vessel's recorded AIS track (D127). Not discharge evidence. */
function VesselContext({ runId, candidateId }: { runId: string; candidateId: string }) {
  const [b, setB] = useState<{ id: string; value: VesselBehaviour | null } | null>(null);
  useEffect(() => {
    let live = true;
    api.behaviour(runId, candidateId).then((value) => live && setB({ id: candidateId, value }))
      .catch(() => live && setB({ id: candidateId, value: null }));
    return () => { live = false; };
  }, [runId, candidateId]);
  if (!b || b.id !== candidateId) return <p className="text-xs text-muted">Loading vessel context…</p>;
  const v = b.value;
  if (!v) return <p className="text-xs text-muted">Vessel context is not available for this run.</p>;
  const ca = v.closest_approach_to_origin_area;
  return (
    <div data-testid="vessel-context" className="mt-2 rounded-md border border-line bg-ink/40 p-2">
      <h3 className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-slate-300">Why this vessel was considered</h3>
      <Facts rows={[
        ["Closest to the possible origin area", ca ? `${ca.distance_m === 0 ? "inside it" : `${(ca.distance_m / 1000).toFixed(2)} km away`} at ${utc(ca.time)} (${ca.status.toLowerCase()} position)` : "never near a mapped origin area"],
        ["Timing", v.hours_before_observation_at_closest_approach !== null ? `${v.hours_before_observation_at_closest_approach} h before the satellite observation` : "–"],
        ["Recorded positions", `${v.reports} reports; longest gap ${v.max_report_gap_minutes ?? "–"} min; ${v.gaps_over_30_minutes} gaps over 30 min`],
        ["Track filled by interpolation", v.interpolated_sample_fraction !== null ? `${Math.round(v.interpolated_sample_fraction * 100)}% of scored times` : "–"],
        ["Movement (derived from positions)", v.derived_speed_knots ? `median ${v.derived_speed_knots.median} kn, max ${v.derived_speed_knots.max} kn; ${v.speed_changes_over_3_knots} speed and ${v.course_changes_over_30_degrees} course changes` : "–"],
        ["Vessel type", v.vessel_type],
      ]} />
      <p className="mt-1 text-[11px] text-muted">{v.semantics}</p>
    </div>
  );
}

export function CandidatesPanel({ runId, candidates, selected, detail, hypotheses, shownHypothesis, time, onSelect, onHypothesis, onTime }: {
  runId?: string | null;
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
      <Section title="Vessel evidence" testid="candidates-panel">
        <p className="text-xs text-muted">No candidates: select a completed run.</p>
      </Section>
    );
  }
  const observed = detail?.samples.filter((s) => s.status === "OBSERVED").length;
  const interpolated = detail?.samples.filter((s) => s.status === "INTERPOLATED").length;
  return (
    <>
      <Section title={`Vessels checked (${candidates.length})`} testid="candidates-panel">
        {!candidates.length && (
          <p className="text-xs text-muted">No recorded vessel had a report in the search domain.</p>
        )}
        <div className="max-h-64 overflow-auto">
          <table className="w-full text-[11px] tabular-nums">
            <thead className="sticky top-0 bg-panel text-left text-muted">
              <tr>
                <th className="font-normal">Vessel</th>
                <th className="font-normal" title="Preliminary compatibility R0 = 0.75 L + 0.25 S">Track match</th>
                <th className="font-normal" title="Forward match F: median IoU of simulated and observed slick">Source test</th>
                <th className="font-normal" title="Final compatibility R = 0.6 R0 + 0.4 F (tested vessels only)">Overall</th>
                <th className="font-normal" title="Time of best compatibility">Closest fit</th>
                <th className="font-normal">Status</th>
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
        <p className="mt-1 text-[11px] text-muted">
          Evidence compatibility scores (0 to 1), not probabilities of responsibility. &ldquo;Track match&rdquo; is how
          well the vessel&apos;s track meets the possible origin area; &ldquo;Source test&rdquo; is how well a simulated
          release from the vessel reproduces the slick; &ldquo;Overall&rdquo; combines both for tested vessels.
          — means unavailable, not zero. Hover a heading for its equation.
        </p>
      </Section>

      {selected && (
        <Section title={`Vessel ${selected.vessel_id}`} testid="candidate-detail">
          {runId && <VesselContext runId={runId} candidateId={selected.id} />}
          <Facts rows={[
            ["Track match", score(selected.preliminary_score)],
            ["Source test (simulated release vs slick)", score(selected.forward_median_iou)],
            ["Overall compatibility", score(selected.final_score)],
            ["Peak compatible time", utc(selected.peak_time)],
            ["Local AIS coverage", percent(selected.local_coverage)],
            ["Global AIS coverage", percent(selected.global_coverage)],
            ["Scored times: reported / interpolated", detail ? `${observed} / ${interpolated}` : "…"],
            ["Usable origin bins", `${selected.eligible_bins ?? "—"} of ${selected.total_bins ?? "—"}`],
            ["Excluded because", selected.exclusions.map(words).join(", ") || "not excluded"],
          ]} />
          <details data-testid="score-equations" className="mt-1 text-[11px]">
            <summary className="cursor-pointer text-muted">Technical score details</summary>
            <Facts rows={[
              ["L (peak fit)", score(selected.peak_fit)],
              ["S (local support)", `${score(selected.support_fit)}${selected.isolated ? " · isolated" : ""}`],
              ["R0 = 0.75 L + 0.25 S", score(selected.preliminary_score)],
              ["F (median IoU)", score(selected.forward_median_iou)],
              ["R = 0.6 R0 + 0.4 F", score(selected.final_score)],
            ]} />
          </details>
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
        <Section title="Test possible sources (forward simulation)" testid="forward-panel">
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
              <p className="mt-1 text-[11px] text-muted">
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
