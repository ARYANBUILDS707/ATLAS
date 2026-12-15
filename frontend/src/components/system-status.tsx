"use client";

import { useCallback, useEffect, useState } from "react";

import { type CheckState, fetchSystemStatus, type SystemStatus } from "@/lib/api";

const POLL_MS = 5000;

const APPEARANCE: Record<CheckState, string> = {
  loading: "bg-slate-400 animate-pulse",
  ok: "bg-emerald-500",
  error: "bg-red-500",
  unknown: "bg-amber-400",
};

const LABELS = {
  backend: { loading: "Checking…", ok: "Connected", error: "Unreachable", unknown: "Unknown" },
  database: { loading: "Checking…", ok: "Ready", error: "Not ready", unknown: "Unknown" },
} satisfies Record<string, Record<CheckState, string>>;

function Indicator({ id, name, state }: { id: keyof typeof LABELS; name: string; state: CheckState }) {
  return (
    <li className="flex items-center" data-testid={`status-${id}`} data-state={state}
      title={`${name}: ${LABELS[id][state]}`}>
      <span aria-hidden className={`h-2.5 w-2.5 rounded-full ${APPEARANCE[state]}`} />
      <span className="sr-only">{name} {LABELS[id][state]}</span>
    </li>
  );
}

export function SystemStatusBar() {
  const [status, setStatus] = useState<SystemStatus>({
    backend: "loading",
    database: "loading",
    checkedAt: null,
  });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let cancelled = false;
    let timer: number | undefined;
    const poll = async () => {
      const next = await fetchSystemStatus();
      if (cancelled) return;
      setStatus(next);
      timer = window.setTimeout(poll, POLL_MS);
    };
    void poll();
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [attempt]);

  const retry = useCallback(() => setAttempt((value) => value + 1), []);

  const trouble = status.backend === "error" || status.database === "error";
  return (
    <div className="flex items-center gap-2 text-xs" role="status" aria-label="System status">
      <ul className="flex items-center gap-1.5 rounded-full bg-white/8 px-2 py-1.5">
        <Indicator id="backend" name="Backend" state={status.backend} />
        <Indicator id="database" name="Database" state={status.database} />
      </ul>
      {trouble && (
        <button type="button" onClick={retry}
          className="rounded-md border border-red-300/50 bg-red-500/15 px-2 py-1 font-medium text-red-100 hover:bg-red-500/25">
          {status.backend === "error" ? "Service unreachable" : "Database not ready"} · Retry
        </button>
      )}
    </div>
  );
}
