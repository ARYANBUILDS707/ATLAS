"use client";

import { type ReactNode, useId, useState } from "react";

// Research-mode building blocks. Same design system as operator mode: light panels, Manrope
// headings, Inter body text, deep navy primary actions and restrained cyan accents.

/** A titled, collapsible panel. Open unless `defaultOpen` is false. */
export function Section({ title, children, aside, testid, defaultOpen = true, step, hint, onOpenChange }: {
  title: string;
  children: ReactNode;
  aside?: ReactNode;
  testid?: string;
  defaultOpen?: boolean;
  step?: number | string;
  hint?: string;
  onOpenChange?: (open: boolean) => void;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const id = useId();
  return (
    <section aria-label={title} data-testid={testid} data-open={open ? "true" : "false"}
      className="rounded-xl border border-slate-200 bg-white">
      <div className="flex items-center justify-between gap-2 px-4 py-3">
        <button type="button" aria-expanded={open} aria-controls={id}
          onClick={() => { setOpen(!open); onOpenChange?.(!open); }}
          className="group flex min-w-0 items-center gap-2 text-left">
          <span aria-hidden className={`text-[11px] text-slate-400 transition-transform ${open ? "rotate-90" : ""}`}>▶</span>
          {step !== undefined && (
            <span aria-hidden className="flex h-5 min-w-5 shrink-0 items-center justify-center rounded-full bg-cyan-50 px-1 text-[11px] font-semibold text-cyan-800 ring-1 ring-cyan-200">
              {step}
            </span>
          )}
          <h2 className="truncate font-display text-[15px] font-semibold text-slate-900 group-hover:text-[#0b2a4a]">
            {title}
          </h2>
        </button>
        {aside}
      </div>
      {open && (
        <div id={id} className="px-4 pb-4">
          {hint && <p className="mb-3 text-[13px] leading-snug text-slate-600">{hint}</p>}
          {children}
        </div>
      )}
    </section>
  );
}

/** A bordered card inside a panel. */
export function Card({ children, tone = "neutral", className = "", testid }: {
  children: ReactNode;
  tone?: Tone;
  className?: string;
  testid?: string;
}) {
  const border = { neutral: "border-slate-200", good: "border-emerald-200", warn: "border-amber-200",
    bad: "border-red-200", accent: "border-cyan-200" }[tone];
  return (
    <div data-testid={testid} className={`rounded-lg border ${border} bg-slate-50/60 p-3 ${className}`}>
      {children}
    </div>
  );
}

/** Empty, loading or error placeholder. */
export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="rounded-lg border border-dashed border-slate-300 px-4 py-5 text-center">
      <p className="text-sm font-medium text-slate-700">{title}</p>
      {children && <div className="mt-1 text-[13px] text-slate-500">{children}</div>}
    </div>
  );
}

const TONES = {
  neutral: "bg-slate-100 text-slate-700 ring-slate-200",
  good: "bg-emerald-50 text-emerald-800 ring-emerald-200",
  warn: "bg-amber-50 text-amber-800 ring-amber-200",
  bad: "bg-red-50 text-red-800 ring-red-200",
  accent: "bg-cyan-50 text-cyan-800 ring-cyan-200",
};

export type Tone = keyof typeof TONES;

export function Badge({ children, tone = "neutral", testid }: {
  children: ReactNode;
  tone?: Tone;
  testid?: string;
}) {
  return (
    <span data-testid={testid}
      className={`inline-block whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ring-1 ${TONES[tone]}`}>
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
      className={`rounded-lg px-3 py-1.5 text-[13px] font-medium transition-colors disabled:cursor-not-allowed ${
        primary
          ? "bg-[#0b2a4a] text-white shadow-sm hover:bg-[#123a63] disabled:bg-slate-300 disabled:text-slate-500"
          : "border border-slate-300 bg-white text-slate-700 hover:bg-slate-50 disabled:text-slate-400"
      } ${props.className ?? ""}`}
    />
  );
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="block text-xs font-medium text-slate-600">
      {label}
      <div className="mt-1">{children}</div>
    </label>
  );
}

export const INPUT =
  "w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-[13px] text-slate-900 placeholder:text-slate-400 focus:border-cyan-600";

export function Facts({ rows }: { rows: [ReactNode, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[minmax(0,44%)_minmax(0,1fr)] gap-x-3 gap-y-1 text-[13px]">
      {rows.map(([name, value], index) => (
        <div key={index} className="contents">
          <dt className="text-slate-500">{name}</dt>
          <dd className="break-words text-slate-900 tabular-nums">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Problem({ error }: { error: { message: string; details?: { field: string; message: string }[] } }) {
  return (
    <div role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-[13px] text-red-800">
      <p className="font-medium">{error.message}</p>
      {!!error.details?.length && (
        <ul className="mt-1 space-y-0.5 text-red-700">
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

/** What a scientific module does, what it needs and what it produces: one short line each. */
export function Explainer({ does, input, output }: { does: ReactNode; input: ReactNode; output: ReactNode }) {
  return (
    <div className="@container">
      <dl data-testid="module-explainer" className="grid gap-2 rounded-xl border border-slate-200 bg-white px-4 py-3 text-[13px] leading-snug @3xl:grid-cols-3 @3xl:gap-4">
        {([["What it does", does], ["Input", input], ["Output", output]] as const).map(([name, text]) => (
          <div key={name} className="grid grid-cols-[88px_minmax(0,1fr)] gap-2 @3xl:block">
            <dt className="pt-px text-xs font-semibold uppercase tracking-wide text-cyan-800">{name}</dt>
            <dd className="text-slate-700 @3xl:mt-1">{text}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

/** A plain heading with an explanation on hover and for screen readers. */
export function Term({ label, explain }: { label: string; explain: string }) {
  return (
    <span title={explain} className="cursor-help underline decoration-slate-300 decoration-dotted underline-offset-2">
      {label}
      <span className="sr-only"> ({explain})</span>
    </span>
  );
}

/** A plain-language panel inside a section (no collapse). */
export function Block({ title, children, aside, testid, className = "" }: {
  title: string;
  children: ReactNode;
  aside?: ReactNode;
  testid?: string;
  className?: string;
}) {
  return (
    <section aria-label={title} data-testid={testid} className={`rounded-xl border border-slate-200 bg-white p-4 ${className}`}>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-display text-[15px] font-semibold text-slate-900">{title}</h3>
        {aside}
      </div>
      {children}
    </section>
  );
}

/** A large number with a label, for counts taken from a run. */
export function Stat({ label, value, note, testid }: { label: string; value: ReactNode; note?: string; testid?: string }) {
  return (
    <div data-testid={testid} className="rounded-lg border border-slate-200 bg-white px-3 py-2">
      <p className="text-xs text-slate-500">{label}</p>
      <p className="font-display text-xl font-semibold tabular-nums text-slate-900">{value}</p>
      {note && <p className="text-[11px] text-slate-500">{note}</p>}
    </div>
  );
}

/** A formula in a readable monospace box. */
export function Equation({ children, testid }: { children: ReactNode; testid?: string }) {
  return (
    <pre data-testid={testid} className="overflow-x-auto whitespace-pre-wrap rounded-lg bg-slate-50 px-3 py-2 font-mono text-[13px] leading-relaxed text-slate-900 ring-1 ring-slate-200">
      {children}
    </pre>
  );
}
