"use client";

import { type ReactNode, useId, useState } from "react";

/** A titled panel section. Collapsible; open unless `defaultOpen` is false. */
export function Section({ title, children, aside, testid, defaultOpen = true, step, hint }: {
  title: string;
  children: ReactNode;
  aside?: ReactNode;
  testid?: string;
  defaultOpen?: boolean;
  step?: number;
  hint?: string;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const id = useId();
  return (
    <section aria-label={title} data-testid={testid} data-open={open ? "true" : "false"}
      className="border-b border-line/80">
      <div className="flex items-center justify-between gap-2 px-4 py-2.5">
        <button type="button" aria-expanded={open} aria-controls={id}
          onClick={() => setOpen(!open)}
          className="group flex min-w-0 items-center gap-2 text-left">
          <span aria-hidden className={`text-[10px] text-muted transition-transform ${open ? "rotate-90" : ""}`}>▶</span>
          {step !== undefined && (
            <span aria-hidden className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full border border-cyan-700/60 bg-cyan-950/40 text-[10px] font-semibold text-cyan-300">
              {step}
            </span>
          )}
          <h2 className="truncate text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-300 group-hover:text-white">
            {title}
          </h2>
        </button>
        {aside}
      </div>
      {open && (
        <div id={id} className="px-4 pb-3">
          {hint && <p className="mb-2 text-[11px] leading-snug text-muted">{hint}</p>}
          {children}
        </div>
      )}
    </section>
  );
}

/** A bordered card inside a section. */
export function Card({ children, tone = "neutral", className = "", testid }: {
  children: ReactNode;
  tone?: Tone;
  className?: string;
  testid?: string;
}) {
  const border = { neutral: "border-line", good: "border-emerald-800/70", warn: "border-amber-800/70",
    bad: "border-red-900", accent: "border-cyan-800/70" }[tone];
  return (
    <div data-testid={testid} className={`rounded-md border ${border} bg-panel-2/60 p-2.5 ${className}`}>
      {children}
    </div>
  );
}

/** Empty, loading or error placeholder. */
export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="rounded-md border border-dashed border-line px-3 py-4 text-center">
      <p className="text-xs font-medium text-slate-300">{title}</p>
      {children && <div className="mt-1 text-[11px] text-muted">{children}</div>}
    </div>
  );
}

const TONES = {
  neutral: "border-line text-slate-300",
  good: "border-emerald-700 text-emerald-300",
  warn: "border-amber-700 text-amber-300",
  bad: "border-red-800 text-red-300",
  accent: "border-cyan-700 text-cyan-300",
};

export type Tone = keyof typeof TONES;

export function Badge({ children, tone = "neutral", testid }: {
  children: ReactNode;
  tone?: Tone;
  testid?: string;
}) {
  return (
    <span
      data-testid={testid}
      className={`inline-block rounded-full border px-2 py-0.5 text-[10.5px] font-medium ${TONES[tone]}`}
    >
      {children}
    </span>
  );
}

export function Button({ primary, ...props }: React.ComponentProps<"button"> & {
  primary?: boolean;
}) {
  return (
    <button
      type="button"
      {...props}
      className={`rounded-md border px-2.5 py-1 text-xs font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-40 ${
        primary
          ? "border-cyan-600 bg-cyan-700 text-white shadow-sm shadow-cyan-950 hover:bg-cyan-600"
          : "border-line bg-panel-2 text-slate-200 hover:border-slate-500 hover:bg-slate-800"
      } ${props.className ?? ""}`}
    />
  );
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="block text-[11px] text-muted">
      {label}
      <div className="mt-0.5">{children}</div>
    </label>
  );
}

export const INPUT =
  "w-full rounded-md border border-line bg-ink px-2 py-1 text-xs text-slate-100 placeholder:text-slate-600 focus:border-cyan-700";

export function Facts({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[minmax(0,42%)_minmax(0,1fr)] gap-x-3 gap-y-0.5 text-xs">
      {rows.map(([name, value]) => (
        <div key={name} className="contents">
          <dt className="text-muted">{name}</dt>
          <dd className="break-words text-slate-200 tabular-nums">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Problem({ error }: { error: { message: string; details?: { field: string; message: string }[] } }) {
  return (
    <div role="alert" className="rounded border border-red-900 bg-red-950/40 px-2 py-1.5 text-xs text-red-200">
      <p className="font-medium">{error.message}</p>
      {!!error.details?.length && (
        <ul className="mt-1 space-y-0.5 text-red-300">
          {error.details.map((detail, index) => (
            <li key={index}>
              <span className="font-mono">{detail.field}</span>: {detail.message}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
