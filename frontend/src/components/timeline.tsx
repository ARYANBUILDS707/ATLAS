"use client";

import { useEffect, useState } from "react";

import { Series } from "@/components/charts";
import { Badge, Button } from "@/components/ui";
import type { SliceInfo } from "@/lib/api";
import { percent, utc } from "@/lib/format";

const PLAY_MS = 600;
const STEPS = [
  { minutes: 0, label: "every scored slice" },
  { minutes: 30, label: "30 min" },
  { minutes: 60, label: "60 min" },
];

/** Times offered for display. Scoring always used every saved slice. */
export function displayTimes(slices: SliceInfo[], minutes: number): string[] {
  if (!slices.length) return [];
  const last = Date.parse(slices[slices.length - 1].time);
  return slices
    .filter((s) => !minutes || (last - Date.parse(s.time)) % (minutes * 60_000) === 0)
    .map((s) => s.time);
}

export function Timeline({ slices, time, onChange }: {
  slices: SliceInfo[];
  time: string | null;
  onChange: (time: string) => void;
}) {
  const [playing, setPlaying] = useState(false);
  const [minutes, setMinutes] = useState(0);
  const times = displayTimes(slices, minutes);
  const current = slices.find((s) => s.time === time) ?? null;
  // The nearest offered time at or before the selected one.
  const index = Math.max(0, times.findLastIndex((t) => time !== null && t <= time));
  const cadence =
    slices.length > 1 ? (Date.parse(slices[1].time) - Date.parse(slices[0].time)) / 60_000 : null;

  useEffect(() => {
    if (!playing) return;
    const timer = window.setTimeout(() => {
      if (index + 1 >= times.length) setPlaying(false);
      else onChange(times[index + 1]);
    }, PLAY_MS);
    return () => window.clearTimeout(timer);
  }, [playing, index, times, onChange]);

  if (!slices.length || !current) {
    return (
      <div className="border-t border-slate-200 bg-white px-4 py-3 text-xs text-slate-500" data-testid="timeline">
        Timeline unavailable: no completed run is selected.
      </div>
    );
  }
  const step = (by: number) => onChange(times[Math.max(0, Math.min(times.length - 1, index + by))]);

  return (
    <div className="border-t border-slate-200 bg-white px-4 py-2" data-testid="timeline">
      <div className="flex flex-wrap items-center gap-2">
        <Button onClick={() => step(-1)} aria-label="Previous time">‹</Button>
        <Button
          primary
          onClick={() => {
            if (!playing && index >= times.length - 1) onChange(times[0]);
            setPlaying(!playing);
          }}
        >
          {playing ? "Pause" : "Play"}
        </Button>
        <Button onClick={() => step(1)} aria-label="Next time">›</Button>
        <output className="ml-1 text-sm font-semibold tabular-nums" data-testid="timeline-time">
          {utc(current.time)}
        </output>
        <Badge tone={current.quality === "normal" ? "good" : current.quality === "degraded" ? "warn" : "bad"} testid="timeline-quality">
          {current.quality} slice
        </Badge>
        <span className="text-xs text-slate-500">
          surviving particles {percent(current.surviving_fraction)}
        </span>
        <label className="ml-auto flex items-center gap-1 text-xs text-slate-500">
          Display step
          <select
            className="rounded border border-slate-200 bg-white px-1 py-0.5 text-xs"
            value={minutes}
            onChange={(event) => setMinutes(Number(event.target.value))}
          >
            {STEPS.map((s) => (
              <option key={s.minutes} value={s.minutes}>{s.label}</option>
            ))}
          </select>
          <span>(scoring every {cadence} min)</span>
        </label>
      </div>
      <input
        type="range"
        aria-label="Historical time (UTC)"
        aria-valuetext={utc(current.time)}
        className="mt-1 w-full accent-sky-500"
        min={0}
        max={times.length - 1}
        value={index}
        onChange={(event) => onChange(times[Number(event.target.value)])}
      />
      {/* On short screens the chart is hidden so the map, timeline and future movement all fit. */}
      <div className="[@media(max-height:820px)]:hidden">
        <Series
          label="Particle survival by time (observation at right)"
          points={slices.map((s) => ({ time: s.time, value: s.surviving_fraction }))}
          marker={current.time}
          onPick={onChange}
        />
      </div>
    </div>
  );
}
