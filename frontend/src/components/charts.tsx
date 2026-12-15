"use client";

import { useState } from "react";

import { clock } from "@/lib/format";

export interface Point {
  time: string;
  value: number | null;
  note?: string;
}

/** One series on a 0-1 scale. Gaps stay gaps: a missing value is never joined or drawn as zero. */
export function Series({ points, label, marker, onPick }: {
  points: Point[];
  label: string;
  marker?: string;
  onPick?: (time: string) => void;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const width = 360;
  const height = 70;
  const x = (i: number) => 4 + (i / Math.max(points.length - 1, 1)) * (width - 8);
  const y = (v: number) => height - 6 - v * (height - 12);

  let path = "";
  let open = false;
  points.forEach((point, i) => {
    if (point.value === null) {
      open = false;
      return;
    }
    path += `${open ? "L" : "M"}${x(i).toFixed(1)},${y(point.value).toFixed(1)}`;
    open = true;
  });

  const nearest = (event: React.MouseEvent<SVGSVGElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    const fraction = (event.clientX - box.left) / box.width;
    return Math.max(0, Math.min(points.length - 1, Math.round(fraction * (points.length - 1))));
  };
  const shown = hover === null ? null : points[hover];
  const marked = points.findIndex((point) => point.time === marker);

  return (
    <figure>
      <figcaption className="flex justify-between text-[11px] text-muted">
        <span>{label}</span>
        <span className="tabular-nums" aria-live="polite">
          {shown
            ? `${clock(shown.time)} · ${shown.value === null ? (shown.note ?? "unavailable") : shown.value.toFixed(2)}`
            : "0 – 1"}
        </span>
      </figcaption>
      <div className="relative">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        preserveAspectRatio="none"
        height={height}
        className="block w-full cursor-crosshair"
        role="img"
        aria-label={`${label}, ${points.filter((p) => p.value !== null).length} of ${points.length} times have a value`}
        onMouseMove={(event) => setHover(nearest(event))}
        onMouseLeave={() => setHover(null)}
        onClick={(event) => onPick?.(points[nearest(event)].time)}
      >
        {[0, 0.5, 1].map((v) => (
          <line key={v} x1={0} x2={width} y1={y(v)} y2={y(v)} stroke="#22324d" strokeWidth={1}
            vectorEffect="non-scaling-stroke" />
        ))}
        {marked >= 0 && (
          <line x1={x(marked)} x2={x(marked)} y1={0} y2={height} stroke="#94a3b8" strokeDasharray="3 3"
            vectorEffect="non-scaling-stroke" />
        )}
        <path d={path} fill="none" stroke="#3987e5" strokeWidth={2} strokeLinejoin="round"
          vectorEffect="non-scaling-stroke" />
        {points.map((point, i) =>
          point.value === null ? (
            <rect key={i} x={x(i) - 1} y={height - 3} width={2} height={3} fill="#475569" />
          ) : null,
        )}
      </svg>
      {/* An HTML dot stays round while the plot stretches. */}
      {shown && shown.value !== null && hover !== null && (
        <span aria-hidden
          className="pointer-events-none absolute h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-panel bg-[#3987e5]"
          style={{ left: `${(x(hover) / width) * 100}%`, top: y(shown.value) }} />
      )}
      </div>
    </figure>
  );
}
