"use client";

import { useState } from "react";

import { Badge, Button, Card, Facts, Field, INPUT, Problem, Section } from "@/components/ui";
import {
  api, type ApiError, type Asset, type Case, type DataMode, type Slick, type UploadKind,
} from "@/lib/api";
import { DASH, shortHash } from "@/lib/format";

const NO_PROVENANCE = { provider: "", product_id: "", license: "" };

const KINDS: { kind: UploadKind; label: string; accept: string; role: string; required: boolean }[] = [
  { kind: "sar_geotiff", label: "SAR GeoTIFF", accept: ".tif,.tiff",
    role: "Satellite image (calibrated Sentinel-1 sigma0) for automatic detection", required: false },
  { kind: "ais_csv", label: "AIS CSV", accept: ".csv",
    role: "Historical vessel reports covering the lookback window", required: true },
  { kind: "forcing_nc", label: "Environmental NetCDF", accept: ".nc",
    role: "Winds and surface currents covering the drift domain", required: true },
  { kind: "slick_geojson", label: "Slick GeoJSON", accept: ".geojson,.json",
    role: "Externally delineated slick outline (optional: detection can supply one)", required: false },
];

export function IntakePanel({ current, assets, onChanged, collapsed = false }: {
  collapsed?: boolean;
  current: Case;
  assets: Asset[];
  onChanged: () => void;
}) {
  const [mode, setMode] = useState<DataMode | "">("");
  const [provenance, setProvenance] = useState(NO_PROVENANCE);
  const [error, setError] = useState<ApiError | null>(null);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const dataMode = current.data_mode === "mixed" ? mode || "mixed" : current.data_mode;

  const run = async (work: () => Promise<unknown>, done: string) => {
    setBusy(true);
    setError(null);
    setNotice("");
    try {
      await work();
      setNotice(done);
      onChanged();
    } catch (problem) {
      setError(problem as ApiError);
    } finally {
      setBusy(false);
    }
  };

  const upload = (kind: UploadKind, label: string, input: HTMLInputElement) => {
    const file = input.files?.[0];
    if (!file) return;
    const query: Record<string, string> = { data_mode: dataMode };
    for (const [key, value] of Object.entries(provenance)) {
      if (value.trim()) query[key] = value.trim();
    }
    // Provenance describes one file, so it is cleared once that file is stored.
    void run(async () => {
      await api.upload(current.id, kind, file, query);
      setProvenance(NO_PROVENANCE);
    }, `${label} stored.`).then(() => {
      input.value = "";
    });
  };

  return (
    <>
      <Section defaultOpen={!collapsed} title="Satellite, vessel and ocean data" step={2} testid="intake-panel"
        hint="Upload the satellite image and supporting datasets. Each file is hashed and stored with its provenance.">
        <div className="space-y-2">
          {current.data_mode === "mixed" && (
            <Field label="Data mode of the next upload">
              <select className={INPUT} value={mode} onChange={(e) => setMode(e.target.value as DataMode)}>
                <option value="">mixed</option>
                <option value="synthetic">synthetic</option>
                <option value="real">real</option>
              </select>
            </Field>
          )}
          <details className="rounded border border-line px-2 py-1">
            <summary className="cursor-pointer text-[11px] text-muted">
              Provenance of the next upload (required for environmental and SAR data)
            </summary>
            <div className="mt-1 space-y-1">
              {(["provider", "product_id", "license"] as const).map((key) => (
                <Field key={key} label={key.replace("_", " ")}>
                  <input className={INPUT} value={provenance[key]}
                    onChange={(e) => setProvenance({ ...provenance, [key]: e.target.value })} />
                </Field>
              ))}
            </div>
          </details>
          {KINDS.map(({ kind, label, accept, role, required }) => {
            const stored = assets.filter((a) => a.kind === kind);
            return (
              <Card key={kind} tone={stored.length ? "good" : required ? "warn" : "neutral"} testid={`asset-${kind}`}>
                <div className="flex items-center justify-between gap-2 text-xs">
                  <span className="font-medium text-slate-100">{label}</span>
                  <Badge tone={stored.length ? "good" : required ? "warn" : "neutral"}>
                    {stored.length ? `${stored.length} stored` : required ? "required" : "missing"}
                  </Badge>
                </div>
                <p className="text-[11px] text-muted">{role}</p>
                <input type="file" accept={accept} aria-label={`Upload ${label}`} disabled={busy}
                  className="mt-1 block w-full text-[11px] text-slate-300 file:mr-2 file:rounded-md file:border file:border-line file:bg-panel file:px-2 file:py-0.5 file:text-[11px] file:text-slate-200 hover:file:border-slate-500"
                  onChange={(e) => upload(kind, label, e.target)} />
                {stored.map((asset) => (
                  <p key={asset.id} className="mt-0.5 text-[11px] text-muted">
                    <span className={asset.data_mode === "real" ? "text-cyan-300" : "text-amber-300"}>{asset.data_mode}</span>
                    {" "}· {asset.provider ?? "provider not stated"} ·{" "}
                    <span className="font-mono">{shortHash(asset.sha256)}</span>
                    {kind === "ais_csv" && asset.coverage && (
                      <> · {String(asset.coverage.accepted)} accepted, {String(asset.coverage.quarantined)} quarantined, {String(asset.coverage.vessels)} vessels</>
                    )}
                  </p>
                ))}
              </Card>
            );
          })}
          {notice && <p role="status" className="text-xs text-emerald-300">{notice}</p>}
          {error && <Problem error={error} />}
        </div>
      </Section>

    </>
  );
}

export function ObservationPanel({ current, slick, onChanged, collapsed = false }: {
  collapsed?: boolean;
  current: Case;
  slick: Slick | null;
  onChanged: () => void;
}) {
  const [notes, setNotes] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const run = async (work: () => Promise<unknown>, done: string) => {
    setBusy(true);
    setError(null);
    setNotice("");
    try {
      await work();
      setNotice(done);
      onChanged();
    } catch (problem) {
      setError(problem as ApiError);
    } finally {
      setBusy(false);
    }
  };
  if (!slick) {
    return (
      <Section title="Review observation" step={4} testid="slick-panel-empty">
        <p className="text-[11px] text-muted">
          No observation yet. Send a detected candidate to review (step 3), upload an outline, or
          use manual annotation (step 6). Nothing is accepted automatically.
        </p>
      </Section>
    );
  }
  const metrics = slick.metrics;
  return (
    <>
      {slick && (
        <Section defaultOpen={!collapsed} title="Review observation" step={4} testid="slick-panel"
          aside={
            <Badge testid="review-status"
              tone={slick.review_status === "accepted" ? "good" : slick.review_status === "rejected" ? "bad" : "warn"}>
              {slick.review_status}
            </Badge>
          }>
          <Facts rows={[
            ["Version", slick.version],
            ["Source", slick.source],
            ["Area", metrics ? `${(metrics.area_m2 / 1e6).toFixed(2)} km²` : DASH],
            ["Perimeter", metrics ? `${(metrics.perimeter_m / 1000).toFixed(1)} km` : DASH],
            ["Compactness", metrics ? metrics.compactness.toFixed(2) : DASH],
            ["Axis ratio", metrics ? metrics.axis_ratio.toFixed(2) : DASH],
            ["Orientation", metrics?.orientation_deg != null ? `${metrics.orientation_deg.toFixed(0)}° from north` : "undefined (near circular)"],
            ["Centroid", metrics ? `${metrics.centroid_lat.toFixed(3)}, ${metrics.centroid_lon.toFixed(3)}` : DASH],
            ["Parts", metrics?.part_count ?? DASH],
          ]} />
          <div className="mt-2 space-y-1">
            <input className={INPUT} placeholder="Review notes" aria-label="Review notes"
              value={notes} onChange={(e) => setNotes(e.target.value)} />
            <div className="flex gap-2">
              <Button primary disabled={busy || slick.review_status === "accepted"}
                onClick={() => void run(() => api.review(current.id, slick.id, "accepted", notes), "Accepted for investigation.")}>
                Accept
              </Button>
              <Button disabled={busy || slick.review_status === "rejected"}
                onClick={() => void run(() => api.review(current.id, slick.id, "rejected", notes), "Rejected.")}>
                Reject
              </Button>
            </div>
            <p className="text-[11px] text-muted">
              Accepted means accepted for investigation, not confirmed oil.
            </p>
          </div>
        </Section>
      )}
      {notice && <p role="status" className="px-4 pb-2 text-xs text-emerald-300">{notice}</p>}
      {error && <div className="px-4 pb-2"><Problem error={error} /></div>}
    </>
  );
}
