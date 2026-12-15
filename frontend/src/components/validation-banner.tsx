"use client";

import { useEffect, useRef, useState } from "react";

import { api, type Validation } from "@/lib/api";

const STATUS_TONE: Record<string, string> = {
  FAILED: "text-red-700", PARTIAL: "text-amber-700", NOT_MET: "text-red-700",
};

/**
 * Compact, persistent research status. Operator mode shows plain wording; research mode shows the
 * explicit scientific status. The details always state all three findings. These are scientific
 * evaluation results, not software errors.
 */
export function ValidationBanner({ research = false }: { research?: boolean }) {
  const [validation, setValidation] = useState<Validation | null>(null);
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    api.methodology().then((m) => setValidation(m.validation)).catch(() => setValidation(null));
  }, []);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", esc); };
  }, [open]);

  const attribution = validation?.scientific_validation ?? "UNKNOWN";
  const mvp = (validation?.mvp_acceptance ?? "UNKNOWN").replaceAll("_", " ");
  const label = !validation
    ? "Validation status unavailable"
    : research
      ? `Attribution ${attribution} · Detection PARTIAL · MVP ${mvp}`
      : "Research prototype — validation incomplete";

  return (
    <div className="relative" ref={box}>
      <button type="button" data-testid="validation-banner" aria-expanded={open} aria-haspopup="dialog"
        onClick={() => setOpen(!open)}
        className="flex max-w-[min(70vw,640px)] items-center gap-2 rounded-full border border-amber-300/40 bg-amber-300/10 py-1 pl-3 pr-2.5 text-xs font-medium text-amber-100 transition-colors hover:bg-amber-300/20">
        <span aria-hidden className="h-2 w-2 shrink-0 rounded-full bg-amber-300" />
        <span className="truncate">{label}</span>
        <span className="shrink-0 rounded-full bg-white/10 px-2 py-0.5 text-[11px] text-amber-50">Details</span>
      </button>
      {open && (
        <div role="dialog" aria-label="Research status and limitations" data-testid="validation-details"
          className="absolute right-0 z-30 mt-2 w-[min(520px,92vw)] rounded-xl border border-slate-200 bg-white p-4 text-sm text-slate-700 shadow-xl">
          <p className="font-display text-base font-semibold text-slate-900">Research prototype</p>
          <p className="mt-1 text-slate-600">
            ATLAS has not been scientifically validated. Its results are leads for expert review,
            never proof of responsibility. The findings below are evaluation results, not software errors.
          </p>
          <dl className="mt-3 divide-y divide-slate-100 rounded-lg border border-slate-200 text-sm">
            {[
              ["Detection validation", "PARTIAL", "Measured on labelled tiles that all contain oil; look-alike false alarms remain."],
              ["Attribution validation", attribution, "Synthetic held-out tests produced false supported leads and seed-dependent decisions."],
              ["Scientific MVP acceptance", mvp, "The acceptance criteria were not met."],
            ].map(([name, value, note]) => (
              <div key={name} className="grid grid-cols-[1fr_auto] gap-x-3 px-3 py-2">
                <dt className="font-medium text-slate-800">{name}</dt>
                <dd className={`font-semibold ${STATUS_TONE[value.replaceAll(" ", "_")] ?? "text-slate-700"}`}>{value}</dd>
                <dd className="col-span-2 text-xs text-slate-500">{note}</dd>
              </div>
            ))}
          </dl>
          {!!validation?.failed_criteria.length && (
            <p className="mt-3 text-xs text-slate-500">
              Failed acceptance criteria{research ? "" : " (internal codes)"}: {validation.failed_criteria.join(", ")}
            </p>
          )}
          {!!validation?.limitations.length && (
            <>
              <p className="mt-3 text-xs font-semibold text-slate-800">Known limitations</p>
              <ul className="mt-1 max-h-48 list-disc space-y-1 overflow-y-auto pl-4 text-xs text-slate-600">
                {validation.limitations.map((l) => <li key={l.code}>{l.statement}</li>)}
              </ul>
            </>
          )}
          <p className="mt-3 text-xs text-slate-500">
            Scores are compatibility indices, not probabilities. A supported lead is an unverified candidate lead.
          </p>
        </div>
      )}
    </div>
  );
}
