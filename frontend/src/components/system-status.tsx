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
    <li className="flex items-center gap-2" data-testid={`status-${id}`} data-state={state}>
      <span aria-hidden className={`h-2.5 w-2.5 rounded-full ${APPEARANCE[state]}`} />
      <span className="text-slate-400">{name}</span>
      <span>{LABELS[id][state]}</span>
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

  return (
    <div className="flex flex-wrap items-center gap-3 text-xs" role="status">
      <ul className="flex flex-wrap gap-3">
        <Indicator id="backend" name="Backend" state={status.backend} />
        <Indicator id="database" name="Database" state={status.database} />
      </ul>
      <button
        type="button"
        onClick={retry}
        className="rounded border border-slate-600 px-2 py-0.5 hover:bg-slate-800"
      >
        Check now
      </button>
      <span className="text-slate-500">
        {status.checkedAt ? `Checked ${status.checkedAt.toISOString().slice(11, 19)} UTC` : ""}
      </span>
    </div>
  );
}
