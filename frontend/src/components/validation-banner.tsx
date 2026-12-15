"use client";

import { useEffect, useState } from "react";

import { api, type Validation } from "@/lib/api";

/** Always visible: compact methodology validation status, expandable to its details. */
export function ValidationBanner() {
  const [validation, setValidation] = useState<Validation | null>(null);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    api.methodology().then((m) => setValidation(m.validation)).catch(() => setValidation(null));
  }, []);

  return (
    <div className="relative">
      <button type="button" data-testid="validation-banner" aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="flex items-center gap-2 rounded-full border border-red-800 bg-red-950/50 px-3 py-1 text-xs font-medium text-red-200 hover:bg-red-950/80">
        <span aria-hidden className="h-2 w-2 animate-pulse rounded-full bg-red-400" />
        {validation
          ? `Methodology validation ${validation.scientific_validation} · MVP acceptance ${validation.mvp_acceptance.replace("_", " ")} (${validation.failed_criteria.join(", ")})`
          : "Methodology validation status unavailable: treat results as unvalidated."}
        <span aria-hidden className="text-red-300/70">{open ? "▲" : "▼"}</span>
      </button>
      {open && (
        <div role="dialog" aria-label="Methodology validation details" data-testid="validation-details"
          className="absolute right-0 z-20 mt-2 w-[min(560px,90vw)] rounded-lg border border-red-900 bg-panel p-3 text-xs text-slate-200 shadow-2xl shadow-black/60">
          <p className="font-semibold text-red-200">
            Scientific attribution validation: {validation?.scientific_validation ?? "unknown"}.
            SAR detection validation: PARTIAL.
          </p>
          <p className="mt-1 text-muted">
            Synthetic held-out tests failed (false supported leads, seed-dependent decisions). Scores
            are compatibility indices, not probabilities. A supported lead is shown as an
            UNVERIFIED CANDIDATE LEAD and never identifies a responsible vessel.
          </p>
          {!!validation?.limitations.length && (
            <ul className="mt-2 list-disc space-y-0.5 pl-4">
              {validation.limitations.map((l) => <li key={l.code}>{l.statement}</li>)}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
