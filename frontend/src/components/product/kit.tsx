"use client";

// Operator-mode building blocks: light panels, clear headings, one primary action at a time.
import Link from "next/link";
import { type ReactNode, useEffect, useRef } from "react";

import type { Asset, Case } from "@/lib/api";
import { CASE_TYPE_LABEL, caseType, type CaseType, shortTitle } from "@/lib/cases";

/** Modal dialog: Escape and the backdrop close it. */
export function Dialog({ title, onClose, children, testid }: { title: string; onClose: () => void; children: ReactNode; testid?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", esc);
    ref.current?.focus();
    return () => document.removeEventListener("keydown", esc);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-slate-900/50 p-4" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div ref={ref} tabIndex={-1} role="dialog" aria-modal="true" aria-label={title} data-testid={testid}
        className="max-h-[90vh] w-full max-w-3xl overflow-y-auto rounded-2xl bg-white p-6 text-slate-800 shadow-2xl outline-none">
        <div className="mb-4 flex items-start justify-between gap-4">
          <h3 className="font-display text-xl font-semibold text-slate-900">{title}</h3>
          <button type="button" onClick={onClose} aria-label="Close" className="rounded-md p-1.5 text-slate-500 hover:bg-slate-100">✕</button>
        </div>
        {children}
      </div>
    </div>
  );
}

export function Page({ title, intro, actions, children, testid }: {
  title: string;
  intro?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  testid?: string;
}) {
  return (
    <div data-testid={testid} className="product flex min-h-0 flex-1 flex-col overflow-y-auto bg-slate-100 text-slate-800">
      <div className="border-b border-slate-200 bg-white px-8 py-4">
        <div className="mx-auto flex max-w-[1500px] flex-wrap items-center justify-between gap-4">
          <div className="min-w-0">
            <h2 className="font-display text-2xl font-bold tracking-tight text-slate-900">{title}</h2>
            {intro && <p className="mt-0.5 max-w-3xl text-sm leading-snug text-slate-600">{intro}</p>}
          </div>
          {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
        </div>
      </div>
      <div className="mx-auto w-full max-w-[1500px] flex-1 px-8 py-6">{children}</div>
    </div>
  );
}

export function Panel({ title, children, className = "", testid, aside }: {
  title?: string;
  children: ReactNode;
  className?: string;
  testid?: string;
  aside?: ReactNode;
}) {
  return (
    <section data-testid={testid} aria-label={title}
      className={`rounded-xl border border-slate-200 bg-white p-4 ${className}`}>
      {title && (
        <div className="mb-3 flex items-center justify-between gap-2">
          <h3 className="font-display text-base font-semibold text-slate-900">{title}</h3>
          {aside}
        </div>
      )}
      {children}
    </section>
  );
}

export function Primary({ children, ...props }: React.ComponentProps<"button">) {
  return (
    <button type="button" {...props}
      className={`rounded-lg bg-[#0b2a4a] px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-[#123a63] disabled:cursor-not-allowed disabled:bg-slate-300 disabled:text-slate-500 ${props.className ?? ""}`}>
      {children}
    </button>
  );
}

export function Secondary({ children, ...props }: React.ComponentProps<"button">) {
  return (
    <button type="button" {...props}
      className={`rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:text-slate-400 ${props.className ?? ""}`}>
      {children}
    </button>
  );
}

export function LinkButton({ href, children, primary }: { href: string; children: ReactNode; primary?: boolean }) {
  return (
    <Link href={href} className={primary
      ? "rounded-lg bg-[#0b2a4a] px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-[#123a63]"
      : "rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"}>
      {children}
    </Link>
  );
}

const TYPE_STYLE: Record<CaseType, string> = {
  real_incident: "bg-teal-50 text-teal-800 ring-teal-200",
  real_benchmark: "bg-sky-50 text-sky-800 ring-sky-200",
  synthetic: "bg-violet-50 text-violet-800 ring-violet-200",
};

export function TypeTag({ c }: { c: Pick<Case, "data_mode" | "title"> }) {
  const t = caseType(c);
  return (
    <span data-testid="case-type" className={`whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ring-1 ${TYPE_STYLE[t]}`}>
      {t === "synthetic" ? "Synthetic demo" : t === "real_benchmark" ? "Detection benchmark" : "Real observation"}
    </span>
  );
}

export function Status({ tone, children, testid }: { tone: "ok" | "wait" | "bad" | "info"; children: ReactNode; testid?: string }) {
  const style = { ok: "bg-emerald-50 text-emerald-800 ring-emerald-200", wait: "bg-amber-50 text-amber-800 ring-amber-200",
    bad: "bg-red-50 text-red-800 ring-red-200", info: "bg-slate-100 text-slate-700 ring-slate-200" }[tone];
  return <span data-testid={testid} className={`whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ring-1 ${style}`}>{children}</span>;
}

export function CasePicker({ cases, value, onChange, filter, label = "Investigation" }: {
  cases: Case[] | null;
  value: string | null;
  onChange: (id: string) => void;
  filter?: (c: Case) => boolean;
  label?: string;
}) {
  const shown = (cases ?? []).filter((c) => !filter || filter(c));
  const groups: [string, Case[]][] = [
    ["Real observations", shown.filter((c) => caseType(c) !== "synthetic")],
    ["Synthetic demos", shown.filter((c) => caseType(c) === "synthetic")],
  ];
  return (
    <label className="flex min-w-0 flex-col gap-1 text-sm font-medium text-slate-700">
      {label}
      <select data-testid="case-picker" value={value ?? ""} onChange={(e) => onChange(e.target.value)}
        className="w-full min-w-0 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 shadow-sm">
        <option value="" disabled>{cases ? "Choose an investigation" : "Loading…"}</option>
        {groups.map(([name, list]) => list.length > 0 && (
          <optgroup key={name} label={name}>
            {list.map((c) => <option key={c.id} value={c.id} title={c.title}>{shortTitle(c.title)}</option>)}
          </optgroup>
        ))}
      </select>
    </label>
  );
}

export function hasSar(assets: Asset[] | undefined) {
  return !!assets?.some((a) => a.kind === "sar_geotiff");
}

export function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex justify-between gap-4 border-b border-slate-100 py-1.5 text-sm last:border-0">
      <span className="text-slate-500">{label}</span>
      <span className="text-right font-medium text-slate-900">{children}</span>
    </div>
  );
}

export { CASE_TYPE_LABEL };

/** A short operator-facing error with the technical detail folded away. */
export function ErrorNote({ error }: { error: { text: string; detail: string } }) {
  return (
    <div role="alert" className="mt-2 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800" data-testid="error-note">
      <p>{error.text}</p>
      <details className="mt-1 text-xs text-red-700"><summary className="cursor-pointer">Technical detail</summary><p className="mt-1 break-words">{error.detail}</p></details>
    </div>
  );
}

export function Segmented<T extends string>({ value, options, onChange, label }: {
  value: T; options: { id: T; label: string }[]; onChange: (v: T) => void; label: string;
}) {
  return (
    <div role="group" aria-label={label} className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5">
      {options.map((o) => (
        <button key={o.id} type="button" aria-pressed={value === o.id} onClick={() => onChange(o.id)}
          className={`rounded-md px-3 py-1 text-xs font-semibold ${value === o.id ? "bg-white text-slate-900 shadow-sm" : "text-slate-500 hover:text-slate-800"}`}>
          {o.label}
        </button>
      ))}
    </div>
  );
}
