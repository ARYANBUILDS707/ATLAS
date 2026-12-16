"use client";

import { useEffect, useRef, useState } from "react";

import { StatusPanel } from "@/components/status-panel";
import { api, type Validation } from "@/lib/api";

/**
 * Compact research-status chip plus a System status button; both open one System & Research Status
 * panel. Operator mode shows plain wording; research mode adds the explicit attribution status.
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

  const label = !validation
    ? "Research prototype"
    : research
      ? `Research prototype · Attribution ${validation.scientific_validation}`
      : "Research prototype";

  return (
    <div className="flex items-center gap-2" ref={box}>
      <button type="button" data-testid="validation-banner" aria-expanded={open} aria-haspopup="dialog"
        onClick={() => setOpen(!open)} title="Scientific validation is incomplete. Open for details."
        className="flex max-w-[min(60vw,420px)] items-center gap-2 rounded-full border border-amber-300/40 bg-amber-300/10 py-1 pl-3 pr-3 text-xs font-medium text-amber-100 transition-colors hover:bg-amber-300/20">
        <span aria-hidden className="h-2 w-2 shrink-0 rounded-full bg-amber-300" />
        <span className="truncate">{label}</span>
      </button>
      <button type="button" data-testid="system-status-button" aria-expanded={open} aria-haspopup="dialog"
        onClick={() => setOpen(!open)}
        className="rounded-full border border-white/25 px-3 py-1 text-xs font-medium text-slate-200 transition-colors hover:border-white/50 hover:text-white">
        System status
      </button>
      {open && <StatusPanel research={research} onClose={() => setOpen(false)} />}
    </div>
  );
}
