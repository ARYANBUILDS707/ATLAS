"use client";

import { useState } from "react";

import { Badge, Button, Facts, Field, INPUT, Problem, Section } from "@/components/ui";
import { api, type ApiError, type Case, type DataMode } from "@/lib/api";
import { utc } from "@/lib/format";

const BLANK = { title: "", data_mode: "synthetic" as DataMode, observation_time: "", horizon_hours: "12" };

export function CasePanel({ cases, selected, onSelect, onCreated, collapsed = false }: {
  collapsed?: boolean;
  cases: Case[];
  selected: Case | null;
  onSelect: (id: string) => void;
  onCreated: (created: Case) => void;
}) {
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState(BLANK);
  const [box, setBox] = useState<Case["bounding_box"]>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  const fromFile = async (file: File | undefined) => {
    if (!file) return;
    try {
      const data = JSON.parse(await file.text());
      setForm({
        title: String(data.title ?? form.title),
        data_mode: data.data_mode ?? form.data_mode,
        observation_time: String(data.observation_time ?? ""),
        horizon_hours: String(data.horizon_hours ?? 12),
      });
      setBox(data.bounding_box ?? null);
    } catch {
      setError({ message: "case.json could not be read", details: [] } as unknown as ApiError);
    }
  };

  const create = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const created = await api.createCase({
        ...form,
        horizon_hours: Number(form.horizon_hours),
        bounding_box: box,
      });
      setOpen(false);
      setForm(BLANK);
      setBox(null);
      onCreated(created);
    } catch (problem) {
      setError(problem as ApiError);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Section
      defaultOpen={!collapsed}
      title="Investigation"
      step={1}
      testid="case-panel"
      aside={<Button onClick={() => setOpen(!open)} aria-expanded={open}>{open ? "Close" : "New case"}</Button>}
    >
      <Field label={`Investigation (${cases.length})`}>
        <select
          className={INPUT}
          value={selected?.id ?? ""}
          onChange={(event) => onSelect(event.target.value)}
          data-testid="case-select"
        >
          <option value="">Select a case…</option>
          {cases.map((item) => (
            <option key={item.id} value={item.id}>
              {item.title} · {utc(item.observation_time)}
            </option>
          ))}
        </select>
      </Field>

      {open && (
        <form onSubmit={create} className="mt-3 space-y-2 rounded border border-line bg-panel-2 p-2">
          <Field label="Prefill from case.json (optional)">
            <input type="file" accept=".json,application/json" className={INPUT}
              onChange={(event) => void fromFile(event.target.files?.[0])} />
          </Field>
          <Field label="Title">
            <input required className={INPUT} value={form.title}
              onChange={(event) => setForm({ ...form, title: event.target.value })} />
          </Field>
          <Field label="Data mode">
            <select className={INPUT} value={form.data_mode}
              onChange={(event) => setForm({ ...form, data_mode: event.target.value as DataMode })}>
              <option value="synthetic">synthetic</option>
              <option value="real">real</option>
              <option value="mixed">mixed</option>
            </select>
          </Field>
          <Field label="Observation time (UTC, e.g. 2026-01-27T13:40:00Z)">
            <input required pattern="\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?Z" className={INPUT}
              value={form.observation_time}
              onChange={(event) => setForm({ ...form, observation_time: event.target.value })} />
          </Field>
          <Field label="Lookback horizon, hours (1–24)">
            <input required type="number" min={1} max={24} step={1} className={INPUT}
              value={form.horizon_hours}
              onChange={(event) => setForm({ ...form, horizon_hours: event.target.value })} />
          </Field>
          {error && <Problem error={error} />}
          <Button primary type="submit" disabled={busy}>Create case</Button>
        </form>
      )}

      {selected && (
        <div className="mt-2 space-y-1.5">
          <Badge tone={selected.data_mode === "real" ? "accent" : "warn"} testid="data-mode">
            {selected.data_mode.toUpperCase()} DATA
          </Badge>
          <Facts rows={[
            ["Observation", utc(selected.observation_time)],
            ["Lookback", `${selected.horizon_hours} h (search range, not slick age)`],
            ["Created", utc(selected.created_at)],
          ]} />
        </div>
      )}
    </Section>
  );
}
