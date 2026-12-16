"use client";

import type { Feature, FeatureCollection, Geometry } from "geojson";
import { type ReactNode, useEffect } from "react";

import type { VectorField } from "@/lib/api";
import { boxOfCoordinates, projector } from "@/lib/vectors";

// Small SVG visualizations of actual data. Nothing here invents values: every mark comes from a prop.

const W = 360, H = 240;

function rings(geometry: Geometry | null | undefined): number[][][] {
  if (!geometry) return [];
  if (geometry.type === "Polygon") return geometry.coordinates as number[][][];
  if (geometry.type === "MultiPolygon") return (geometry.coordinates as number[][][][]).flat();
  return [];
}

function pathOf(geometry: Geometry | null | undefined, project: (lon: number, lat: number) => [number, number]) {
  return rings(geometry).map((ring) =>
    ring.map(([lon, lat], i) => `${i ? "L" : "M"}${project(lon, lat).map((n) => n.toFixed(1)).join(",")}`).join("") + "Z").join("");
}

/** Wind or current arrows on a plain grid, coloured by speed, with a speed scale. */
export function VectorFieldSvg({ field, marker, palette, testid }: {
  field: VectorField;
  marker?: [number, number] | null;
  palette: [string, string, string];
  testid?: string;
}) {
  const box = boxOfCoordinates([field.vectors.map(([lon, lat]) => [lon, lat])]);
  if (!box || !field.max_speed) return <p className="p-4 text-sm text-slate-500">No valid vectors at this time.</p>;
  const project = projector(box, W, H, 14);
  const cell = (field.grid_step_deg ?? 0.25);
  const color = (rel: number) => (rel < 0.5 ? mix(palette[0], palette[1], rel * 2) : mix(palette[1], palette[2], (rel - 0.5) * 2));
  const cellPx = Math.abs(project(box[0] + cell, box[1])[0] - project(box[0], box[1])[0]);
  return (
    <figure data-testid={testid} className="relative">
      <svg viewBox={`0 0 ${W} ${H}`} className="block h-[210px] w-full rounded-lg bg-[#0b1f3a]" role="img"
        aria-label={`${field.field} vectors at ${field.time}, up to ${field.max_speed.toFixed(1)} m/s`}>
        {field.vectors.map(([lon, lat, u, v], i) => {
          const speed = Math.hypot(u, v);
          const rel = speed / field.max_speed!;
          const [x, y] = project(lon, lat);
          const len = cellPx * (0.3 + 0.6 * rel);
          const angle = Math.atan2(-v, u);
          const x2 = x + Math.cos(angle) * len, y2 = y + Math.sin(angle) * len;
          const head = (turn: number) => [x2 + Math.cos(angle + Math.PI + turn) * len * 0.35, y2 + Math.sin(angle + Math.PI + turn) * len * 0.35];
          const [h1, h2] = [head(0.5), head(-0.5)];
          return (
            <g key={i} stroke={color(rel)} strokeWidth={1.4} strokeLinecap="round" fill="none">
              <line x1={x} y1={y} x2={x2} y2={y2} />
              <polyline points={`${h1[0]},${h1[1]} ${x2},${y2} ${h2[0]},${h2[1]}`} />
            </g>
          );
        })}
        {marker && (() => {
          const [x, y] = project(marker[0], marker[1]);
          return <g><circle cx={x} cy={y} r={6} fill="none" stroke="#fb923c" strokeWidth={2} /><circle cx={x} cy={y} r={2} fill="#fb923c" /></g>;
        })()}
      </svg>
      <figcaption className="mt-1.5 flex items-center gap-2 text-xs text-slate-600">
        <span>0</span>
        <span aria-hidden className="h-2 flex-1 rounded-full" style={{ background: `linear-gradient(90deg,${palette.join(",")})` }} />
        <span className="tabular-nums">{field.max_speed.toFixed(1)} m/s</span>
      </figcaption>
    </figure>
  );
}

function mix(a: string, b: string, t: number) {
  const pa = [1, 3, 5].map((i) => parseInt(a.slice(i, i + 2), 16));
  const pb = [1, 3, 5].map((i) => parseInt(b.slice(i, i + 2), 16));
  return `rgb(${pa.map((v, i) => Math.round(v + (pb[i] - v) * Math.min(1, Math.max(0, t)))).join(",")})`;
}

/** Recorded vessel tracks as thin lines; optional highlighted track and slick marker. */
export function TracksSvg({ tracks, marker, testid }: { tracks: FeatureCollection; marker?: [number, number] | null; testid?: string }) {
  const box = boxOfCoordinates(tracks.features.map((f) => (f.geometry as { coordinates: unknown }).coordinates));
  if (!box) return <p className="p-4 text-sm text-slate-500">No tracks.</p>;
  const project = projector(box, W, H, 10);
  return (
    <svg data-testid={testid} viewBox={`0 0 ${W} ${H}`} className="block h-[210px] w-full rounded-lg bg-[#0b1f3a]" role="img"
      aria-label={`${tracks.features.length} recorded vessel tracks`}>
      {tracks.features.map((f: Feature, i) => {
        const coords = (f.geometry as { coordinates: number[][] }).coordinates;
        return <polyline key={i} fill="none" stroke="#7dd3fc" strokeOpacity={0.55} strokeWidth={0.8}
          points={coords.map(([lon, lat]) => project(lon, lat).map((n) => n.toFixed(1)).join(",")).join(" ")} />;
      })}
      {marker && (() => {
        const [x, y] = project(marker[0], marker[1]);
        return <g><circle cx={x} cy={y} r={7} fill="none" stroke="#fb923c" strokeWidth={2} /><circle cx={x} cy={y} r={2.5} fill="#fb923c" /></g>;
      })()}
    </svg>
  );
}

/** Horizontal bars on a 0-1 scale (compatibility indices); missing values shown as "not tested". */
export function HBars({ rows, onSelect, testid, unit = "", wide = false }: {
  rows: { key: string; label: string; value: number | null; tone?: string; selected?: boolean; note?: string; text?: string }[];
  onSelect?: (key: string) => void;
  testid?: string;
  unit?: string;
  wide?: boolean;
}) {
  return (
    <ul data-testid={testid} className="space-y-1.5">
      {rows.map((row) => (
        <li key={row.key}>
          <button type="button" onClick={() => onSelect?.(row.key)} disabled={!onSelect}
            className={`grid w-full ${wide ? "grid-cols-[minmax(0,11rem)_minmax(0,1fr)_4.4rem]" : "grid-cols-[minmax(0,7.5rem)_minmax(0,1fr)_4.4rem]"} items-center gap-2 rounded-md px-1.5 py-1 text-left text-[13px] ${row.selected ? "bg-cyan-50 ring-1 ring-cyan-600" : onSelect ? "hover:bg-slate-50" : ""}`}>
            <span className={`truncate text-xs text-slate-700 ${wide ? "" : "font-mono"}`} title={row.label}>{row.label}</span>
            <span className="relative h-3.5 rounded-full bg-slate-100">
              {row.value !== null && (
                <span className="absolute inset-y-0 left-0 rounded-full" style={{ width: `${Math.max(1.5, Math.min(1, row.value) * 100)}%`, background: row.tone ?? "#0e7490" }} />
              )}
            </span>
            <span className="text-right text-xs tabular-nums text-slate-700">{row.text ?? (row.value === null ? (row.note ?? "–") : `${row.value.toFixed(2)}${unit}`)}</span>
          </button>
        </li>
      ))}
    </ul>
  );
}

/** Grouped vertical bars: one group per item, one bar per metric (0-1). */
export function GroupedBars({ groups, metrics, testid }: {
  groups: { label: string; values: (number | null)[] }[];
  metrics: { label: string; color: string }[];
  testid?: string;
}) {
  const gw = 100 / Math.max(groups.length, 1);
  return (
    <figure data-testid={testid}>
      <div className="relative h-40 border-b border-l border-slate-300">
        {[0.25, 0.5, 0.75, 1].map((t) => (
          <div key={t} className="absolute inset-x-0 border-t border-dashed border-slate-200" style={{ bottom: `${t * 100}%` }}>
            <span className="absolute -left-7 -translate-y-1/2 text-[11px] text-slate-400">{t.toFixed(2)}</span>
          </div>
        ))}
        {groups.map((g, gi) => (
          <div key={g.label} className="absolute bottom-0 flex h-full items-end justify-center gap-0.5" style={{ left: `${gi * gw + gw * 0.12}%`, width: `${gw * 0.76}%` }}>
            {g.values.map((v, mi) => (
              <div key={mi} title={`${g.label}, ${metrics[mi].label}: ${v === null ? "not measured" : v.toFixed(2)}`}
                className="flex-1 rounded-t-sm" style={{ height: `${(v ?? 0) * 100}%`, background: metrics[mi].color, opacity: v === null ? 0.15 : 1 }} />
            ))}
          </div>
        ))}
      </div>
      <div className="relative mt-1 h-8">
        {groups.map((g, gi) => (
          <span key={g.label} className="absolute text-center text-[11px] leading-tight text-slate-600" style={{ left: `${gi * gw}%`, width: `${gw}%` }}>{g.label}</span>
        ))}
      </div>
      <figcaption className="flex flex-wrap gap-3 text-xs text-slate-600">
        {metrics.map((m) => <span key={m.label} className="flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-sm" style={{ background: m.color }} />{m.label}</span>)}
      </figcaption>
    </figure>
  );
}

/** Area of the inner and outer simulated regions against time, with the shown hour marked. */
export function AreaChart({ points, marker, testid }: {
  points: { hour: number; inner: number | null; outer: number | null }[];
  marker: number;
  testid?: string;
}) {
  const w = 360, h = 150, pad = 28;
  const maxH = Math.max(1, ...points.map((p) => p.hour));
  const maxA = Math.max(0.1, ...points.map((p) => p.outer ?? 0));
  const x = (hr: number) => pad + (hr / maxH) * (w - pad - 8);
  const y = (a: number) => h - 20 - (a / maxA) * (h - 34);
  const line = (key: "inner" | "outer") => points.filter((p) => p[key] !== null)
    .map((p, i) => `${i ? "L" : "M"}${x(p.hour).toFixed(1)},${y(p[key]!).toFixed(1)}`).join("");
  return (
    <figure data-testid={testid}>
      <svg viewBox={`0 0 ${w} ${h}`} className="block h-auto w-full" role="img" aria-label="Simulated area against time">
        <line x1={pad} x2={w - 8} y1={h - 20} y2={h - 20} stroke="#cbd5e1" />
        <line x1={pad} x2={pad} y1={10} y2={h - 20} stroke="#cbd5e1" />
        <text x={pad - 4} y={14} textAnchor="end" fontSize="10" fill="#64748b">{maxA.toFixed(0)}</text>
        <text x={pad - 4} y={h - 20} textAnchor="end" fontSize="10" fill="#64748b">0</text>
        <text x={w - 8} y={h - 6} textAnchor="end" fontSize="10" fill="#64748b">+{maxH} h</text>
        <text x={pad} y={h - 6} fontSize="10" fill="#64748b">observation</text>
        <path d={line("outer")} fill="none" stroke="#c98500" strokeWidth={2} strokeDasharray="5 3" />
        <path d={line("inner")} fill="none" stroke="#c2410c" strokeWidth={2.2} />
        <line x1={x(marker)} x2={x(marker)} y1={10} y2={h - 20} stroke="#0b2a4a" strokeDasharray="3 3" />
      </svg>
      <figcaption className="flex flex-wrap gap-3 text-xs text-slate-600">
        <span className="flex items-center gap-1"><span className="h-0.5 w-4 bg-[#c2410c]" />Inner region (50%), km²</span>
        <span className="flex items-center gap-1"><span className="h-0 w-4 border-t-2 border-dashed border-[#c98500]" />Outer region (90%), km²</span>
      </figcaption>
    </figure>
  );
}

/** Observed slick against one simulated footprint, drawn on the same scale so overlap is visible. */
export function FootprintCompare({ observed, simulated, title, stats, testid }: {
  observed: Geometry | null | undefined;
  simulated: Geometry | null | undefined;
  title: string;
  stats: ReactNode;
  testid?: string;
}) {
  const box = boxOfCoordinates([rings(observed), rings(simulated)]);
  const w = 220, h = 170;
  const project = box ? projector(box, w, h, 10) : null;
  return (
    <figure data-testid={testid} className="min-w-0 rounded-lg border border-slate-200 bg-white p-2">
      <figcaption className="mb-1 text-[13px] font-semibold text-slate-900">{title}</figcaption>
      {project ? (
        <svg viewBox={`0 0 ${w} ${h}`} className="block h-auto w-full rounded-md bg-slate-50" role="img" aria-label={`${title}: observed and simulated slick`}>
          <path d={pathOf(simulated, project)} fill="#9085e9" fillOpacity={0.35} stroke="#7c6fe0" strokeWidth={1.5} strokeDasharray="4 2" />
          <path d={pathOf(observed, project)} fill="#d95926" fillOpacity={0.45} stroke="#d95926" strokeWidth={1.5} style={{ mixBlendMode: "multiply" }} />
        </svg>
      ) : <p className="py-10 text-center text-xs text-slate-500">No simulated footprint (hypothesis not valid).</p>}
      <div className="mt-1.5 text-xs text-slate-700">{stats}</div>
    </figure>
  );
}

/** A left-to-right pipeline of steps, e.g. SAR input → U-Net++ → mask. */
export function Pipeline({ steps }: { steps: string[] }) {
  return (
    <ol aria-label="Method pipeline" className="flex flex-wrap items-center gap-1 text-[11px] font-medium">
      {steps.map((step, i) => (
        <li key={step} className="flex items-center gap-1">
          <span className={`rounded-md px-1.5 py-0.5 ${i === 0 ? "bg-slate-800 text-white" : i === steps.length - 1 ? "bg-cyan-100 text-cyan-900" : "bg-slate-100 text-slate-700"}`}>{step}</span>
          {i < steps.length - 1 && <span aria-hidden className="text-slate-400">→</span>}
        </li>
      ))}
    </ol>
  );
}

/** A slide-over panel from the right; kept mounted so forms keep their state. */
export function Drawer({ open, title, onClose, children, testid }: {
  open: boolean;
  title: string;
  onClose: () => void;
  children: ReactNode;
  testid?: string;
}) {
  useEffect(() => {
    if (!open) return;
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [open, onClose]);
  return (
    <div hidden={!open} className="fixed inset-0 z-40">
      <div className="absolute inset-0 bg-slate-900/40" onMouseDown={onClose} />
      <aside role="dialog" aria-label={title} data-testid={testid}
        className="absolute inset-y-0 right-0 flex w-full max-w-[760px] flex-col bg-slate-50 shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-200 bg-white px-5 py-3">
          <h2 className="font-display text-lg font-semibold text-slate-900">{title}</h2>
          <button type="button" onClick={onClose} aria-label="Close" className="rounded-md p-1.5 text-slate-500 hover:bg-slate-100">✕</button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto p-5">{children}</div>
      </aside>
    </div>
  );
}

/** Polygon outline helper for map layers. */
export const asFeature = (geometry: Geometry | null | undefined, properties: Record<string, unknown> = {}): Feature | null =>
  geometry ? { type: "Feature", properties, geometry } : null;

/** ILLUSTRATION (not data): how a current and a share of the wind add up to a particle's drift. */
export function ParticleIllustration({ windage }: { windage: string }) {
  return (
    <figure data-testid="particle-illustration" className="rounded-lg border border-slate-200 bg-white p-2">
      <svg viewBox="0 0 220 110" className="block h-auto w-full" role="img" aria-label="Illustration: current plus a share of the wind moves each particle">
        <defs>
          <marker id="ah" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="6" markerHeight="6" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="context-stroke" /></marker>
        </defs>
        <circle cx="40" cy="72" r="5" fill="#0b2a4a" />
        <line x1="40" y1="72" x2="118" y2="72" stroke="#0e7490" strokeWidth="3" markerEnd="url(#ah)" />
        <line x1="40" y1="72" x2="64" y2="38" stroke="#d97706" strokeWidth="3" markerEnd="url(#ah)" />
        <line x1="40" y1="72" x2="128" y2="42" stroke="#0b2a4a" strokeWidth="3.5" strokeDasharray="2 3" markerEnd="url(#ah)" />
        <text x="122" y="76" fontSize="10" fill="#0e7490">current</text>
        <text x="52" y="30" fontSize="10" fill="#b45309">wind × windage</text>
        <text x="132" y="42" fontSize="10" fill="#0b2a4a">drift</text>
        <text x="4" y="104" fontSize="9" fill="#64748b">Illustration only, not data. Windage here: {windage}.</text>
      </svg>
    </figure>
  );
}

/** ILLUSTRATION (not data): the three simulations on one time axis. */
export function SimulationTimeline({ highlight }: { highlight: "back" | "test" | "future" }) {
  const rows: { key: "back" | "test" | "future"; label: string; from: number; to: number; color: string }[] = [
    { key: "back", label: "Historical backtracking", from: 50, to: 8, color: "#0e7490" },
    { key: "test", label: "Candidate forward test", from: 8, to: 50, color: "#7c6fe0" },
    { key: "future", label: "Possible future movement", from: 50, to: 92, color: "#c98500" },
  ];
  return (
    <figure data-testid="simulation-timeline" className="rounded-lg border border-slate-200 bg-white p-2">
      <svg viewBox="0 0 220 86" className="block h-auto w-full" role="img" aria-label="Illustration: backtracking runs before the observation, forward tests run up to it, future movement runs after it">
        <line x1="8" x2="212" y1="70" y2="70" stroke="#cbd5e1" />
        <line x1="110" x2="110" y1="6" y2="74" stroke="#0b2a4a" strokeDasharray="3 3" />
        <text x="110" y="83" fontSize="9" textAnchor="middle" fill="#0b2a4a">satellite image</text>
        <text x="8" y="83" fontSize="9" fill="#64748b">earlier</text>
        <text x="212" y="83" fontSize="9" textAnchor="end" fill="#64748b">later</text>
        {rows.map((r, i) => {
          const x1 = 8 + (r.from / 100) * 204, x2 = 8 + (r.to / 100) * 204, y = 16 + i * 17;
          return (
            <g key={r.key} opacity={r.key === highlight ? 1 : 0.35}>
              <line x1={x1} x2={x2} y1={y} y2={y} stroke={r.color} strokeWidth={r.key === highlight ? 4 : 2.5} />
              <polygon points={`${x2},${y} ${x2 + (x2 > x1 ? -6 : 6)},${y - 3.5} ${x2 + (x2 > x1 ? -6 : 6)},${y + 3.5}`} fill={r.color} />
              <text x={x2 > x1 ? x1 : x2} y={y - 5} fontSize="8.5" fill="#334155">{r.label}</text>
            </g>
          );
        })}
      </svg>
      <figcaption className="text-[11px] text-slate-500">Illustration only, not data.</figcaption>
    </figure>
  );
}

/** A compact row of real run values. */
export function MetricRow({ items, testid }: { items: [string, string][]; testid?: string }) {
  return (
    <dl data-testid={testid} className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-slate-200 bg-slate-200 sm:grid-cols-4">
      {items.map(([k, v]) => (
        <div key={k} className="bg-white px-3 py-2"><dt className="text-[11px] text-slate-500">{k}</dt><dd className="font-display text-base font-semibold tabular-nums text-slate-900">{v}</dd></div>
      ))}
    </dl>
  );
}

/** Small on/off chips for map layers. */
export function LayerChips({ chips, testid }: { chips: { key: string; label: string; on: boolean; toggle: () => void; swatch: string }[]; testid?: string }) {
  return (
    <div data-testid={testid} role="group" aria-label="Map layers" className="flex flex-wrap gap-1.5">
      {chips.map((c) => (
        <button key={c.key} type="button" aria-pressed={c.on} onClick={c.toggle}
          className={`flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium ring-1 ${c.on ? "bg-slate-900 text-white ring-slate-900" : "bg-white text-slate-700 ring-slate-300 hover:bg-slate-50"}`}>
          <span aria-hidden className="h-2 w-3 rounded-sm" style={{ background: c.swatch }} />{c.label}
        </button>
      ))}
    </div>
  );
}
