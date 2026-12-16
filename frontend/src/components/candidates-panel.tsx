import { useEffect, useState } from "react";

import { Series } from "@/components/charts";
import { isV3, num, type ScienceConfig } from "@/components/research/config";
import { FootprintCompare, HBars } from "@/components/research/viz";
import { Badge, Block, Button, Equation, Facts, Section, Stat, Term } from "@/components/ui";
import type { Geometry } from "geojson";
import {
  api, type Candidate, type CandidateDetail, type DecisionDetail, type Hypothesis, type Run, type VesselBehaviour,
} from "@/lib/api";
import { clock, percent, score, utc, words } from "@/lib/format";

export function hypothesisKey(h: Hypothesis) {
  return `${h.hypothesis.bin_order}-${h.hypothesis.shape}`;
}

const EXPLAIN = {
  L: "Peak fit: the highest compatibility f(t) between the vessel's position and the possible-origin density over all times.",
  S: "Local support: the mean compatibility within the support window around the peak, so a single lucky time counts less.",
  R0: "Historical compatibility: weighted combination of peak fit and local support.",
  F: "Forward simulation fit: median intersection over union between simulated releases from the vessel and the observed slick.",
  R: "Combined compatibility: weighted combination of historical compatibility and forward simulation fit; only for forward-tested vessels.",
};

/** Plain-language context from the vessel's recorded AIS track (D127). Not discharge evidence. */
function VesselContext({ runId, candidateId }: { runId: string; candidateId: string }) {
  const [b, setB] = useState<{ id: string; value: VesselBehaviour | null } | null>(null);
  useEffect(() => {
    let live = true;
    api.behaviour(runId, candidateId).then((value) => live && setB({ id: candidateId, value }))
      .catch(() => live && setB({ id: candidateId, value: null }));
    return () => { live = false; };
  }, [runId, candidateId]);
  if (!b || b.id !== candidateId) return <p className="text-[13px] text-slate-500">Loading vessel context…</p>;
  const v = b.value;
  if (!v) return <p className="text-[13px] text-slate-500">Vessel context is not available for this run.</p>;
  const ca = v.closest_approach_to_origin_area;
  return (
    <div data-testid="vessel-context" className="rounded-lg border border-slate-200 bg-slate-50 p-3">
      <h4 className="mb-2 text-xs font-semibold uppercase tracking-wide text-cyan-800">Why this vessel was considered</h4>
      <Facts rows={[
        ["Closest approach to the possible origin", ca ? `${ca.distance_m === 0 ? "inside it" : `${(ca.distance_m / 1000).toFixed(2)} km away`} at ${utc(ca.time)} (${ca.status.toLowerCase()} position)` : "never near a mapped origin area"],
        ["Timing", v.hours_before_observation_at_closest_approach !== null ? `${v.hours_before_observation_at_closest_approach} h before the satellite observation` : "–"],
        ["Recorded positions", `${v.reports} reports, ${v.first_report ? clock(v.first_report) : "–"} to ${v.last_report ? clock(v.last_report) : "–"}`],
        ["Reporting gaps", `longest ${v.max_report_gap_minutes ?? "–"} min; ${v.gaps_over_30_minutes} gaps over 30 min (never interpolated across)`],
        ["Track filled by interpolation", v.interpolated_sample_fraction !== null ? `${Math.round(v.interpolated_sample_fraction * 100)}% of scored times` : "–"],
        ["Speed (derived from positions)", v.derived_speed_knots ? `median ${v.derived_speed_knots.median} kn, max ${v.derived_speed_knots.max} kn; ${v.speed_changes_over_3_knots} speed changes over 3 kn` : "–"],
        ["Course", `${v.course_changes_over_30_degrees} course changes over 30°`],
        ["Vessel type", v.vessel_type],
      ]} />
      <p className="mt-2 text-xs text-slate-500">{v.semantics}</p>
    </div>
  );
}

/** Each gate of the decision rules, evaluated with the run's own numbers. The recorded decision is authoritative. */
function LeaderGates({ leader, second, config, decision, best }: {
  leader: Candidate;
  second: Candidate | null;
  config: ScienceConfig;
  decision: DecisionDetail | null;
  best: Hypothesis | null;
}) {
  const g = config.gates ?? {};
  const fs = leader.forward_summary;
  const usable = !!fs && fs.scheduled > 0 && 2 * fs.valid >= fs.scheduled && best?.status === "VALID";
  const margin = second?.final_score != null && leader.final_score != null ? leader.final_score - second.final_score : null;
  const rows: [string, boolean | null, string][] = [
    ["Historical compatibility R0 is high enough", leader.preliminary_score === null || g.min_preliminary_score === undefined ? null : leader.preliminary_score >= g.min_preliminary_score,
      `R0 ${score(leader.preliminary_score)}; minimum ${num(g.min_preliminary_score)}`],
    ["Forward simulation fit F is high enough", leader.forward_median_iou === null || g.min_forward_score === undefined ? null : leader.forward_median_iou >= g.min_forward_score,
      `F ${score(leader.forward_median_iou)}; minimum ${num(g.min_forward_score)}`],
    ["Forward evidence is usable", fs && best ? usable : null,
      !fs ? "not forward tested" : `${fs.valid} of ${fs.scheduled} release hypotheses valid; the best (point release at the peak) ${!best ? "is shown when this vessel is selected" : best.status === "VALID" ? "is valid" : "is not valid"}`],
    ["Best hypothesis kept enough particles", best ? !best.degraded : null,
      best?.survival != null ? `${percent(best.survival)} survived; degraded below ${num((g.survival_degraded_below ?? 0) * 100, 0)}%` : "–"],
    ["Clear lead over the next tested vessel", margin === null || g.ambiguity_margin === undefined ? (second ? null : true) : margin > g.ambiguity_margin,
      margin === null ? (second ? "–" : "no other tested vessel") : `lead ${score(margin)}; must exceed ${num(g.ambiguity_margin)}`],
    ["Ranking stable under sensitivity variants", decision?.rank_flip === null || decision?.eligibility_instability === null || !decision ? null : !decision.rank_flip && !decision.eligibility_instability,
      decision ? `rank flips: ${decision.rank_flip ? "yes" : "no"}; eligibility changes: ${decision.eligibility_instability ? "yes" : "no"}` : "–"],
  ];
  return (
    <div data-testid="leader-gates" className="mt-3 rounded-lg border border-slate-200 p-3">
      <h4 className="font-display text-sm font-semibold text-slate-900">Why the highest-ranked vessel may still not be a supported lead</h4>
      <p className="mt-1 text-xs text-slate-600">
        Vessel <span className="font-mono">{leader.vessel_id}</span> has the highest combined compatibility, but a lead also needs every gate below.
        These checks use this run&apos;s numbers and configuration; the recorded decision below is authoritative.
      </p>
      <ul className="mt-2 space-y-1 text-[13px]">
        {rows.map(([name, ok, detail]) => (
          <li key={name} className="flex gap-2">
            <span aria-hidden className={`mt-1 h-2.5 w-2.5 shrink-0 rounded-full ${ok === null ? "bg-slate-300" : ok ? "bg-emerald-500" : "bg-red-500"}`} />
            <span><span className="font-medium text-slate-900">{name}</span>
              <span className="sr-only">{ok === null ? " (not applicable)" : ok ? " (met)" : " (not met)"}</span>
              <span className="block text-xs text-slate-500">{detail}</span></span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function VesselAnalysis({ observedSlick, run, candidates, selected, detail, hypotheses, shownHypothesis, time, onSelect, onHypothesis, onTime, availableVessels, decision, decisionPanel }: {
  observedSlick: Geometry | null;
  run: Run | null;
  candidates: Candidate[] | null;
  selected: Candidate | null;
  detail: CandidateDetail | null;
  hypotheses: Hypothesis[];
  shownHypothesis: string | null;
  time: string | null;
  onSelect: (vesselId: string) => void;
  onHypothesis: (key: string) => void;
  onTime: (time: string) => void;
  availableVessels: number | null;
  decision: DecisionDetail | null;
  decisionPanel: React.ReactNode;
}) {
  const [allMatches, setAllMatches] = useState(false);
  const [allRanked, setAllRanked] = useState(false);
  if (!candidates || !run) {
    return (
      <>
        <Block title="Vessel analysis" testid="candidates-panel">
          <p className="text-[13px] text-slate-500">No candidates: select a completed run.</p>
        </Block>
        {decisionPanel}
      </>
    );
  }
  const config = (run.config ?? {}) as ScienceConfig;
  const s = config.scoring ?? {};
  const v3 = isV3(run.methodology_id);
  const eligible = candidates.filter((c) => c.selection && c.selection !== "EXCLUDED");
  const tested = candidates.filter((c) => c.forward_summary !== null);
  const byR0 = [...candidates].sort((a, b) => (b.preliminary_score ?? -1) - (a.preliminary_score ?? -1));
  const ranked = [...candidates].sort((a, b) =>
    (b.final_score ?? -1) - (a.final_score ?? -1) || (b.preliminary_score ?? -1) - (a.preliminary_score ?? -1));
  const leader = ranked[0]?.final_score != null ? ranked[0] : null;
  const second = ranked[1]?.final_score != null ? ranked[1] : null;
  const leaderBest = leader && selected?.id === leader.id ? hypotheses.find((h) => h.hypothesis.best) ?? null : null;
  const pointHyp = hypotheses.find((h) => h.hypothesis.best) ?? hypotheses.find((h) => h.hypothesis.shape === "point") ?? null;
  const movingHyp = hypotheses.find((h) => h.hypothesis.shape === "moving" && h.hypothesis.bin_order === pointHyp?.hypothesis.bin_order)
    ?? hypotheses.find((h) => h.hypothesis.shape === "moving") ?? null;
  const overlap = pointHyp?.status === "VALID" ? pointHyp.iou : null;
  const interpretation = !selected ? "" : overlap === null
    ? `Vessel ${selected.vessel_id} was ranked on its track alone. Compatibility with the possible origin is not responsibility for the spill.`
    : `A simulated release from vessel ${selected.vessel_id} overlaps the observed slick by IoU ${score(overlap)} (1 means identical)` +
      `${pointHyp?.centroid_error_m != null ? `, with centres ${(pointHyp.centroid_error_m / 1000).toFixed(1)} km apart` : ""}. ` +
      `${overlap < 0.1 ? "That is very little overlap, so this vessel is a weak source candidate." : overlap < 0.3 ? "That is partial overlap." : "That is substantial overlap, still only a lead for experts."} Compatibility is not responsibility.`;
  const LIMIT = 10;
  const observed = detail?.samples.filter((x) => x.status === "OBSERVED").length;
  const interpolated = detail?.samples.filter((x) => x.status === "INTERPOLATED").length;
  const rowClass = (c: Candidate) =>
    `cursor-pointer border-t border-slate-100 ${selected?.id === c.id ? "bg-cyan-50" : "hover:bg-slate-50"}`;
  const th = "px-2 py-1.5 text-left font-medium";

  return (
    <>
      <div data-testid="vessel-counts" className="grid grid-cols-2 gap-2 lg:grid-cols-4">
        <Stat label="Vessels in the AIS data" value={availableVessels ?? "–"} note="recorded in the uploaded files" />
        <Stat label="Assessed" value={candidates.length} note="had a position in the search domain" />
        <Stat label="Eligible" value={eligible.length} note="passed the coverage and score gates" />
        <Stat label="Forward-tested" value={tested.length} note="simulated as possible sources" />
      </div>

      <Block title="Vessels ranked by combined compatibility" testid="ranking-chart"
        aside={<span className="text-xs text-slate-500">Compatibility index, not responsibility</span>}>
        <HBars testid="rank-bars" onSelect={(key) => onSelect(key)}
          rows={ranked.slice(0, 8).map((c) => ({
            key: c.vessel_id, label: c.vessel_id, selected: selected?.id === c.id,
            value: c.final_score ?? c.preliminary_score,
            tone: c.final_score !== null ? "#0e7490" : "#94a3b8",
            note: c.final_score !== null ? "" : "R0 only",
          }))} />
        <p className="mt-2 flex flex-wrap gap-x-4 text-xs text-slate-500">
          <span className="flex items-center gap-1"><span className="h-2 w-3 rounded-sm bg-[#0e7490]" />forward-tested: combined R</span>
          <span className="flex items-center gap-1"><span className="h-2 w-3 rounded-sm bg-[#94a3b8]" />not tested: historical R0 only</span>
        </p>
      </Block>

      {selected && (
        <Block title={`Vessel ${selected.vessel_id}`} testid="selected-vessel-visual"
          aside={<Badge tone={selected.final_score !== null ? "accent" : "neutral"}>{selected.final_score !== null ? "forward-tested" : "not forward-tested"}</Badge>}>
          <div className="space-y-3">
            <div data-testid="vessel-three-bars">
              <HBars rows={[
                { key: "r0", label: "Historical", value: selected.preliminary_score, tone: "#0e7490" },
                { key: "f", label: "Forward sim.", value: selected.forward_median_iou, tone: "#7c6fe0", note: "not tested" },
                { key: "r", label: "Combined", value: selected.final_score, tone: "#0b2a4a", note: "not tested" },
              ]} />
              <p className="mt-1 text-[11px] text-slate-500">Historical compatibility, forward simulation compatibility and final combined compatibility (0 to 1).</p>
            </div>
            <div className="min-w-0">
              {hypotheses.length ? (
                <div className="grid grid-cols-2 gap-2" data-testid="footprint-pair">
                  {([pointHyp, movingHyp] as const).map((h, i) => (
                    <FootprintCompare key={i} testid={i ? "footprint-moving" : "footprint-point"}
                      title={i ? "Moving release" : "Point release"} observed={observedSlick}
                      simulated={(h?.footprint?.geometry as Geometry | undefined) ?? null}
                      stats={h ? (h.status === "VALID"
                        ? <>IoU <b>{score(h.iou)}</b> · centroid <b>{h.centroid_error_m === null ? "–" : `${(h.centroid_error_m / 1000).toFixed(1)} km`}</b></>
                        : <>{h.status.toLowerCase()}{h.reason ? `: ${h.reason.toLowerCase().replaceAll("_", " ")}` : ""}</>) : "not scheduled"} />
                  ))}
                </div>
              ) : <p className="text-[13px] text-slate-500">This vessel was not forward-tested, so there is no simulated slick to compare.</p>}
              <p data-testid="vessel-interpretation" className="mt-2 text-[13px] text-slate-800">{interpretation}</p>
            </div>
          </div>
          <p className="mt-2 text-[11px] text-slate-500">Orange: observed slick. Purple dashed: simulated slick from this vessel. Overlap area divided by combined area is the IoU.</p>
        </Block>
      )}

      <Section title="Score equations" testid="score-equations" defaultOpen={false}>
        {v3 ? (
          <>
            <Equation>{`f(t) = compatibility of the vessel's position with the origin density at time t (0 to 1)
L  = max f(t)
S  = mean f(t) within ±${num(s.support_window_minutes, 0)} min of the peak
R0 = ${num(s.peak_weight)} L + ${num(s.support_weight)} S
F  = median IoU of the valid forward release hypotheses
R  = ${num(s.preliminary_weight)} R0 + ${num(s.forward_weight)} F`}</Equation>
            <p className="mt-2 text-xs text-slate-500">Weights from this run&apos;s configuration ({run.methodology_id}). Scores are compatibility indices, not probabilities.</p>
          </>
        ) : <p className="text-[13px] text-slate-600">The score equations for {run.methodology_id ?? "this methodology"} are not described in this interface.</p>}
      </Section>

      <Section defaultOpen={false} title="A. Historical matching" testid="matching-panel"
        hint="How well each vessel's recorded track passes through the possible origin areas at the right time. Ordered by historical compatibility R0.">
        <div className="overflow-x-auto">
          <table className="w-full text-[13px] tabular-nums">
            <thead className="bg-slate-50 text-xs text-slate-600">
              <tr>
                <th className={th}>Vessel</th>
                <th className={th}><Term label="Peak fit (L)" explain={EXPLAIN.L} /></th>
                <th className={th}><Term label="Local support (S)" explain={EXPLAIN.S} /></th>
                <th className={th}><Term label="Historical compatibility (R0)" explain={EXPLAIN.R0} /></th>
                <th className={th}>Peak time</th>
                <th className={th}>Status</th>
              </tr>
            </thead>
            <tbody>
              {(allMatches ? byR0 : byR0.slice(0, LIMIT)).map((c) => (
                <tr key={c.id} data-testid="match-row" onClick={() => onSelect(c.vessel_id)} className={rowClass(c)}>
                  <td className="px-2 py-1.5 font-mono">{c.vessel_id}</td>
                  <td className="px-2">{score(c.peak_fit)}</td>
                  <td className="px-2">{score(c.support_fit)}{c.isolated ? " · isolated" : ""}</td>
                  <td className="px-2 font-medium">{score(c.preliminary_score)}</td>
                  <td className="px-2">{clock(c.peak_time)}</td>
                  <td className="px-2 text-slate-600">{c.selection === "SHORTLISTED" ? "shortlisted" : words(c.selection ?? "excluded")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {byR0.length > LIMIT && (
          <Button className="mt-2" onClick={() => setAllMatches(!allMatches)}>
            {allMatches ? `Show the top ${LIMIT}` : `Show all ${byR0.length} assessed vessels`}
          </Button>
        )}
      </Section>

      <Section defaultOpen={false} title="B. Forward simulation" testid="forward-summary"
        hint={`Each shortlisted vessel is simulated as a source: oil is released from its track at its best-matching times and drifted forward to the satellite time, then compared with the observed slick.`}>
        {!tested.length ? <p className="text-[13px] text-slate-500">No vessel was forward tested in this run.</p> : (
          <div className="overflow-x-auto">
            <table className="w-full text-[13px] tabular-nums">
              <thead className="bg-slate-50 text-xs text-slate-600">
                <tr>
                  <th className={th}>Vessel</th>
                  <th className={th}>Valid hypotheses</th>
                  <th className={th}><Term label="Forward simulation fit (F)" explain={EXPLAIN.F} /></th>
                  <th className={th}>Best IoU</th>
                  <th className={th}>Range</th>
                </tr>
              </thead>
              <tbody>
                {tested.map((c) => (
                  <tr key={c.id} onClick={() => onSelect(c.vessel_id)} className={rowClass(c)}>
                    <td className="px-2 py-1.5 font-mono">{c.vessel_id}</td>
                    <td className="px-2">{c.forward_summary!.valid} of {c.forward_summary!.scheduled}</td>
                    <td className="px-2 font-medium">{score(c.forward_median_iou)}</td>
                    <td className="px-2">{score(c.forward_summary!.best_iou)}</td>
                    <td className="px-2">{score(c.forward_summary!.min_iou)}–{score(c.forward_summary!.best_iou)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className="mt-2 text-xs text-slate-500">Forward testing reuses the backtracking transport model, so agreement is consistency, not independent verification.</p>
      </Section>

      <Section defaultOpen={false} title="C. Final ranking" testid="candidates-panel"
        hint="Combined compatibility R for forward-tested vessels; — means not tested (unavailable), not zero.">
        <div className="overflow-x-auto">
          <table className="w-full text-[13px] tabular-nums">
            <thead className="bg-slate-50 text-xs text-slate-600">
              <tr>
                <th className={th}>Vessel</th>
                <th className={th}><Term label="Historical compatibility (R0)" explain={EXPLAIN.R0} /></th>
                <th className={th}><Term label="Forward simulation fit (F)" explain={EXPLAIN.F} /></th>
                <th className={th}><Term label="Combined compatibility (R)" explain={EXPLAIN.R} /></th>
                <th className={th}>Peak time</th>
                <th className={th}>Status</th>
              </tr>
            </thead>
            <tbody>
              {(allRanked ? ranked : ranked.slice(0, LIMIT)).map((c) => (
                <tr key={c.id} data-testid="candidate-row" aria-selected={selected?.id === c.id}
                  onClick={() => onSelect(c.vessel_id)} className={rowClass(c)}>
                  <td className="px-2 py-1.5">
                    <button type="button" className="font-mono underline-offset-2 hover:underline">{c.vessel_id}</button>
                  </td>
                  <td className="px-2">{score(c.preliminary_score)}</td>
                  <td className="px-2">{score(c.forward_median_iou)}</td>
                  <td className="px-2 font-medium">{score(c.final_score)}</td>
                  <td className="px-2">{clock(c.peak_time)}</td>
                  <td className="px-2 text-slate-600">{c.selection === "SHORTLISTED" ? "tested" : words(c.selection ?? "excluded")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {ranked.length > LIMIT && (
          <Button className="mt-2" onClick={() => setAllRanked(!allRanked)}>
            {allRanked ? `Show the top ${LIMIT}` : `Show all ${ranked.length} vessels`}
          </Button>
        )}
        {leader && v3 && <LeaderGates leader={leader} second={second} config={config} decision={decision} best={leaderBest} />}
        {leader && v3 && selected?.id !== leader.id && (
          <p className="mt-1 text-xs text-slate-500">Select {leader.vessel_id} to include its best release hypothesis in these checks.</p>
        )}
      </Section>

      {decisionPanel}

      {selected && (
        <Section defaultOpen={false} title={`D. Vessel ${selected.vessel_id}: track and AIS diagnostics`} testid="candidate-detail"
          hint="Selected vessel evidence: its recorded track, how its scores were calculated and how simulated releases from it compare with the slick.">
          <div className="space-y-3">
            {run && <VesselContext runId={run.id} candidateId={selected.id} />}
            <Facts rows={[
              ["Peak compatible time", utc(selected.peak_time)],
              ["Local AIS coverage", percent(selected.local_coverage)],
              ["Global AIS coverage", percent(selected.global_coverage)],
              ["Scored times: reported / interpolated", detail ? `${observed} / ${interpolated}` : "…"],
              ["Usable origin times", `${selected.eligible_bins ?? "—"} of ${selected.total_bins ?? "—"}`],
              ["Excluded because", selected.exclusions.map(words).join(", ") || "not excluded"],
            ]} />
            {v3 && (
              <div data-testid="score-calculation">
                <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-cyan-800">Score calculation for this vessel</h4>
                <Equation>{[
                  `R0 = ${num(s.peak_weight)} × ${score(selected.peak_fit)} + ${num(s.support_weight)} × ${score(selected.support_fit)}` +
                    (selected.peak_fit !== null && selected.support_fit !== null && s.peak_weight !== undefined && s.support_weight !== undefined
                      ? ` = ${(s.peak_weight * selected.peak_fit + s.support_weight * selected.support_fit).toFixed(2)}` : ""),
                  `   recorded R0 = ${score(selected.preliminary_score)}`,
                  selected.final_score === null
                    ? "R  = not calculated: this vessel was not forward tested"
                    : `R  = ${num(s.preliminary_weight)} × ${score(selected.preliminary_score)} + ${num(s.forward_weight)} × ${score(selected.forward_median_iou)}` +
                      (selected.preliminary_score !== null && selected.forward_median_iou !== null && s.preliminary_weight !== undefined && s.forward_weight !== undefined
                        ? ` = ${(s.preliminary_weight * selected.preliminary_score + s.forward_weight * selected.forward_median_iou).toFixed(2)}` : "") +
                      `\n   recorded R  = ${score(selected.final_score)}`,
                ].join("\n")}</Equation>
              </div>
            )}
            {detail && (
              <Series label="Compatibility f(t) over the historical window (click to set the map time)" marker={time ?? undefined} onPick={onTime}
                points={detail.fit_series.map(([t, v]) => ({ time: t, value: v, note: "no position or origin support" }))} />
            )}
            <div>
              <p className="text-xs font-semibold uppercase tracking-wide text-cyan-800">AIS anomalies (context only, never scored)</p>
              <ul className="mt-1 text-[13px]">
                {selected.anomalies.map((a, i) => (
                  <li key={i}><Badge tone="warn">{words(a.type)}</Badge> {clock(a.start)}–{clock(a.end)}</li>
                ))}
                {!selected.anomalies.length && <li className="text-slate-500">none recorded</li>}
              </ul>
            </div>
          </div>
        </Section>
      )}

      {selected && (
        <Section defaultOpen={false} title="Release hypotheses for this vessel" testid="forward-panel"
          hint={`A point release puts all oil at the vessel's position at one time. A moving release spreads it along the track over ${num(config.forward?.moving_release_minutes, 0)} minutes around that time. Each is drifted forward to the satellite time; click a row to show its simulated slick on the map beside the observed one.`}>
          {!hypotheses.length && <p className="text-[13px] text-slate-500">This vessel was not forward tested.</p>}
          {!!hypotheses.length && (
            <>
              {selected.forward_summary && (
                <p className="mb-2 text-[13px]">
                  Median IoU <b>{score(selected.forward_summary.median_iou)}</b>, best {score(selected.forward_summary.best_iou)};{" "}
                  {selected.forward_summary.valid} of {selected.forward_summary.scheduled} hypotheses valid.
                </p>
              )}
              <div className="overflow-x-auto">
                <table className="w-full text-[13px] tabular-nums">
                  <thead className="bg-slate-50 text-xs text-slate-600">
                    <tr>
                      <th className={th}>Release</th><th className={th}>IoU</th>
                      <th className={th}>Particles surviving</th><th className={th}>Centroid error</th>
                      <th className={th}>Slick covered</th>
                    </tr>
                  </thead>
                  <tbody>
                    {hypotheses.map((h) => (
                      <tr key={hypothesisKey(h)} data-testid="hypothesis-row" title={h.reason ?? undefined}
                        onClick={() => onHypothesis(hypothesisKey(h))}
                        aria-selected={shownHypothesis === hypothesisKey(h)}
                        className={`cursor-pointer border-t border-slate-100 ${shownHypothesis === hypothesisKey(h) ? "bg-cyan-50" : "hover:bg-slate-50"}`}>
                        <td className="px-2 py-1.5">
                          <button type="button" className="text-left hover:underline">
                            {h.hypothesis.shape === "point" ? "Point" : "Moving"} release, {clock(h.hypothesis.bin_time)}{h.hypothesis.best ? " ★" : ""}
                          </button>
                        </td>
                        <td className="px-2">{h.status === "VALID" ? score(h.iou) : h.status.toLowerCase()}</td>
                        <td className="px-2">{percent(h.survival)}{h.degraded ? " ⚠ degraded" : ""}</td>
                        <td className="px-2">{h.centroid_error_m === null ? "—" : `${(h.centroid_error_m / 1000).toFixed(1)} km`}</td>
                        <td className="px-2">{percent(h.observed_coverage)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="mt-2 text-xs text-slate-600">
                ★ best hypothesis: the point release at the peak time. <b>Intersection over union (IoU)</b> is the area where the simulated and observed slicks overlap divided by the area covered by either, on the {num((config.density?.grid_cell_m ?? 0) / 1000, 1)} km grid: 0 means no overlap, 1 means identical.
              </p>
            </>
          )}
        </Section>
      )}
    </>
  );
}
