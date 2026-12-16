"use client";

import { useEffect, useState } from "react";

import { AreaChart, MetricRow, SimulationTimeline } from "@/components/research/viz";
import { Badge, Block, Button } from "@/components/ui";
import type { Asset, Forecast } from "@/lib/api";
import { percent, utc } from "@/lib/format";

const km2 = (m2: number | undefined) => (m2 === undefined ? "unavailable" : `${(m2 / 1e6).toFixed(1)} km²`);

/** The future-movement timeline: its own control, separate from the historical timeline. */
export function DriftBar({ forecast, hours, onChange }: {
  forecast: Forecast;
  hours: number;
  onChange: (hours: number) => void;
}) {
  const [playing, setPlaying] = useState(false);
  const max = forecast.hours ?? 0;
  useEffect(() => {
    if (!playing) return;
    const timer = window.setTimeout(() => {
      if (hours >= max) setPlaying(false);
      else onChange(hours + 1);
    }, 700);
    return () => window.clearTimeout(timer);
  }, [playing, hours, max, onChange]);
  const shown = forecast.slices.find((s) => s.hours_after === hours);
  const reasons = [...new Set(forecast.attempts.flatMap((a) => a.failures.map((f) => f.message)))];

  return (
    <div data-testid="forecast" className="flex flex-wrap items-center gap-3 border-t border-slate-200 bg-white px-4 py-2.5 text-[13px]">
      <span className="font-medium text-slate-900" title="Forward drift of the observed slick: a model simulation, not a forecast">Possible future movement</span>
      {forecast.status === "AVAILABLE" ? (
        <>
          <Button primary onClick={() => { if (!playing && hours >= max) onChange(0); setPlaying(!playing); }}>
            {playing ? "Pause" : "Play"}
          </Button>
          <input type="range" aria-label="Forward drift hours" min={0} max={max} step={1}
            value={hours} onChange={(e) => { setPlaying(false); onChange(Number(e.target.value)); }}
            className="min-w-0 flex-1 accent-amber-600" />
          <output data-testid="forecast-time" className="whitespace-nowrap font-semibold tabular-nums text-slate-900">
            {hours === 0 ? `observation (up to +${max} h)` : `+${hours} h · ${shown?.time.slice(11, 16)} UTC · ${Math.round((shown?.surviving_fraction ?? 0) * 100)}% surviving`}
          </output>
          <span className="basis-full text-xs text-slate-500">Retrospective simulation, not a validated forecast; not used in the vessel scores.</span>
        </>
      ) : (
        <span className="text-slate-600">
          {forecast.status === "NOT_RUN" ? forecast.semantics : `Unavailable: ${reasons.join("; ")}`}
        </span>
      )}
    </div>
  );
}

export function DriftPanels({ forecast, hours, forcing }: { forecast: Forecast | null; hours: number; forcing: Asset | null }) {
  const slice = forecast?.slices.find((s) => s.hours_after === hours) ?? null;
  const last = forecast?.slices.at(-1) ?? null;
  const coverageEnd = typeof forcing?.coverage?.time_end === "string" ? forcing.coverage.time_end : null;
  const available = forecast?.status === "AVAILABLE";
  const points = (forecast?.slices ?? []).map((s) => ({
    hour: s.hours_after, inner: s.area_m2?.["0.5"] !== undefined ? s.area_m2["0.5"] / 1e6 : null,
    outer: s.area_m2?.["0.9"] !== undefined ? s.area_m2["0.9"] / 1e6 : null }));
  return (
    <>
      {available ? (
        <MetricRow testid="drift-metrics" items={[
          ["Simulation horizon", `${forecast!.hours} h`],
          ["Particles surviving", percent(last?.surviving_fraction)],
          ["Inner region now", km2(slice?.area_m2?.["0.5"])],
          ["Outer region now", km2(slice?.area_m2?.["0.9"])],
        ]} />
      ) : null}
      <Block title="Area over time" testid="drift-results"
        aside={forecast && <Badge tone={available ? "accent" : "neutral"}>{available ? "Retrospective simulation" : forecast.status.replaceAll("_", " ").toLowerCase()}</Badge>}>
        {!forecast ? <p className="text-[13px] text-slate-500">Select a completed run.</p>
          : !available ? (
            <p className="text-[13px] text-slate-700">Not available: the environmental data do not extend far enough after the observation, and ATLAS does not extrapolate missing data. The historical results are not affected.</p>
          ) : (
            <>
              <AreaChart testid="area-chart" points={points} marker={hours} />
              <p className="mt-1 text-xs text-slate-500">Outer region at the end: {km2(last?.area_m2?.["0.9"])}. Environmental data available until {coverageEnd ? utc(coverageEnd) : "not recorded"}.</p>
            </>
          )}
        {forecast && <p className="mt-2 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-900">{forecast.semantics}</p>}
      </Block>
      <div data-testid="simulation-comparison">
        <SimulationTimeline highlight="future" />
        <p className="mt-1 text-xs text-slate-600">Backtracking looks earlier, forward tests end at the image, future movement continues after it. Only the last is shown here.</p>
      </div>
    </>
  );
}
