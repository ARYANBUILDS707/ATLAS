"use client";

import { useState } from "react";

import { Badge, Button, Card, Facts, Field, INPUT, Problem, Section } from "@/components/ui";
import {
  api, type ApiError, type Asset, type Case, type DataMode, type Slick, type UploadKind,
} from "@/lib/api";
import { DASH, shortHash } from "@/lib/format";

const NO_PROVENANCE = { provider: "", product_id: "", license: "" };

type Source = {
  key: string;
  kind: UploadKind;
  title: string;
  label: string; // the upload control's accessible name
  accept: string;
  contains: string;
  why: string;
  expected: string;
  format: string;
  required: boolean;
};

// What each data source is and why ATLAS needs it. Values shown beside these come only from the
// stored files; nothing here describes a file that was not uploaded.
const SOURCES: Source[] = [
  { key: "sar_geotiff", kind: "sar_geotiff", title: "Sentinel-1 satellite radar", label: "Upload SAR GeoTIFF", accept: ".tif,.tiff",
    contains: "Calibrated radar backscatter (sigma0) of the sea surface, VV and optionally VH polarisation, about 10 m pixels.",
    why: "Oil damps the small waves that reflect radar, so a slick appears darker than the sea around it. Detection runs on this image.",
    expected: "Copernicus Sentinel-1 IW GRD (ESA)", format: "GeoTIFF, one band per polarisation, sigma0 in dB or linear", required: false },
  { key: "ais_csv", kind: "ais_csv", title: "NOAA MarineCadastre AIS", label: "Upload AIS CSV", accept: ".csv",
    contains: "Ship position reports from the Automatic Identification System: vessel identifier, time, latitude and longitude.",
    why: "To find vessels whose recorded tracks passed the possible origin of the slick at the right time.",
    expected: "NOAA / BOEM MarineCadastre daily archives (US waters)", format: "CSV in the ATLAS column layout", required: true },
  { key: "forcing_nc", kind: "forcing_nc", title: "ERA5 atmospheric wind", label: "Upload Environmental NetCDF", accept: ".nc",
    contains: "Hourly wind 10 m above the sea (u10 east and v10 north components) from the ERA5 reanalysis.",
    why: "Wind drags floating oil; the drift model adds a small share of the wind to the current.",
    expected: "ECMWF ERA5 via the Copernicus Climate Data Store", format: "NetCDF, normalised by ATLAS together with the currents", required: true },
  { key: "forcing_nc-currents", kind: "forcing_nc", title: "Copernicus Marine ocean currents", label: "Upload combined wind and current file", accept: ".nc",
    contains: "Surface ocean current velocity (uo east and vo north) from the global ocean physics analysis.",
    why: "Currents carry the oil; they are the main term of the drift model.",
    expected: "Copernicus Marine GLOBAL_ANALYSISFORECAST_PHY_001_024", format: "NetCDF, the same normalised file as the wind", required: true },
];

const str = (value: unknown) => (value === null || value === undefined ? null : String(value));
const range = (start: unknown, end: unknown) =>
  str(start) && str(end) ? `${String(start).slice(0, 16).replace("T", " ")} to ${String(end).slice(0, 16).replace("T", " ")} UTC` : "not recorded";
const box = (c: Record<string, unknown>) =>
  [c.min_lon, c.min_lat, c.max_lon, c.max_lat].every((v) => typeof v === "number")
    ? `${c.min_lat}° to ${c.max_lat}° N, ${c.min_lon}° to ${c.max_lon}° E` : "not recorded";

/** Facts from the stored file's coverage record. Only recorded values are shown. */
function coverageRows(source: Source, asset: Asset, current: Case): [string, string][] {
  const c = asset.coverage ?? {};
  if (source.kind === "sar_geotiff") {
    const b = Array.isArray(c.bounds_wgs84) ? (c.bounds_wgs84 as number[]) : null;
    return [
      ["Observation time", `${current.observation_time.slice(0, 16).replace("T", " ")} UTC (case observation)`],
      ["Area", b ? `${b[1].toFixed(3)}° to ${b[3].toFixed(3)}° N, ${b[0].toFixed(3)}° to ${b[2].toFixed(3)}° E` : "not recorded"],
      ["Raster", c.width ? `${c.width} × ${c.height} pixels, ${c.bands ?? "?"} band(s), ${c.pixel_width_m ?? "?"} m` : "not recorded"],
    ];
  }
  if (source.kind === "ais_csv") {
    return [
      ["Time covered", range(c.time_start, c.time_end)],
      ["Position reports", c.accepted !== undefined ? `${Number(c.accepted).toLocaleString("en-US")} accepted of ${Number(c.rows ?? 0).toLocaleString("en-US")} rows` : "not recorded"],
      ["Vessels", str(c.vessels) ?? "not recorded"],
      ["Removed", c.duplicate !== undefined ? `${c.duplicate} duplicates, ${c.rejected ?? 0} rejected, ${c.quarantined ?? 0} quarantined` : "not recorded"],
    ];
  }
  const rows: [string, string][] = [["Time covered", range(c.time_start, c.time_end)], ["Area", box(c)]];
  if (source.key === "forcing_nc") {
    rows.push(["Time step", c.native_cadence_s ? `${Number(c.native_cadence_s) / 3600} h` : "not recorded"],
      ["Strongest wind", typeof c.max_wind_ms === "number" ? `${c.max_wind_ms.toFixed(1)} m/s` : "not recorded"]);
  } else {
    rows.push(["Grid spacing", typeof c.grid_spacing_lat_deg === "number" ? `${c.grid_spacing_lat_deg.toFixed(3)}°` : "not recorded"],
      ["Strongest current", typeof c.max_current_ms === "number" ? `${c.max_current_ms.toFixed(2)} m/s` : "not recorded"],
      ["Waves (Stokes drift) included", c.includes_stokes_drift === false ? "no" : c.includes_stokes_drift === true ? "yes" : "not recorded"]);
  }
  return rows;
}

function SourceCard({ source, stored, current, busy, onUpload }: {
  source: Source;
  stored: Asset[];
  current: Case;
  busy: boolean;
  onUpload: (input: HTMLInputElement) => void;
}) {
  const latest = stored.at(-1) ?? null;
  const tone = stored.length ? "good" : source.required ? "warn" : "neutral";
  return (
    <article data-testid={`asset-${source.key}`} aria-label={source.title}
      className="flex flex-col rounded-xl border border-slate-200 bg-white p-4">
      <div className="flex items-start justify-between gap-2">
        <h3 className="font-display text-[15px] font-semibold text-slate-900">{source.title}</h3>
        <Badge tone={tone}>{stored.length ? `${stored.length} stored` : source.required ? "required" : "missing"}</Badge>
      </div>
      <p className="mt-1 text-[13px] text-slate-700">{source.contains}</p>
      <p className="mt-1 text-[13px] text-slate-500"><span className="font-medium text-slate-600">Why ATLAS needs it: </span>{source.why}</p>
      <div className="mt-3">
        <Facts rows={[
          ["Provider", latest ? (latest.provider ?? "provider not stated") : `expected: ${source.expected}`],
          ["Format", source.format],
          ...(latest ? coverageRows(source, latest, current) : [["Status", "No file uploaded yet"] as [string, string]]),
        ]} />
      </div>
      {latest && (
        <details className="mt-2 text-[13px]">
          <summary className="cursor-pointer text-slate-500">Technical details: provenance, hashes and licence</summary>
          <div className="mt-2 space-y-2">
            {stored.map((asset) => (
              <div key={asset.id} className="rounded-lg bg-slate-50 p-2">
                <Facts rows={[
                  ["Data", asset.data_mode],
                  ["Product", asset.product_id ?? "not stated"],
                  ["Licence", asset.license ?? "not stated"],
                  ["SHA-256", <span key="h" className="break-all font-mono text-xs">{asset.sha256}</span>],
                  ["Size", `${(asset.size_bytes / 1024 / 1024).toFixed(1)} MB`],
                  ["Stored", `${asset.created_at.slice(0, 16).replace("T", " ")} UTC`],
                ]} />
                {asset.coverage && (
                  <pre className="mt-2 overflow-x-auto whitespace-pre-wrap break-all rounded bg-white p-2 font-mono text-xs text-slate-600 ring-1 ring-slate-200">
                    {JSON.stringify(asset.coverage, null, 1)}
                  </pre>
                )}
              </div>
            ))}
          </div>
        </details>
      )}
      <label className="mt-auto pt-3 text-xs font-medium text-slate-600">
        {stored.length ? "Replace or add a file" : "Upload a file"}
        <input type="file" accept={source.accept} aria-label={source.label} disabled={busy}
          className="mt-1 block w-full text-[13px] text-slate-700 file:mr-2 file:rounded-lg file:border file:border-slate-300 file:bg-white file:px-3 file:py-1 file:text-[13px] file:font-medium file:text-slate-700 hover:file:bg-slate-50"
          onChange={(e) => onUpload(e.target)} />
      </label>
      {source.key === "forcing_nc-currents" && (
        <p className="mt-1 text-xs text-slate-500">Wind and currents arrive in one normalised file; uploading here or on the wind card stores the same kind of file.</p>
      )}
    </article>
  );
}

export function IntakePanel({ current, assets, onChanged }: {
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

  const slicks = assets.filter((a) => a.kind === "slick_geojson");
  return (
    <div data-testid="intake-panel" className="space-y-4">
      <div className="rounded-xl border border-slate-200 bg-white p-4">
        <div className="flex flex-wrap items-start gap-4">
          <details className="min-w-[260px] flex-1 text-[13px]">
            <summary className="cursor-pointer font-medium text-slate-700">
              Provenance of the next upload <span className="font-normal text-slate-500">(required for environmental and satellite data)</span>
            </summary>
            <div className="mt-2 grid gap-2 sm:grid-cols-3">
              {(["provider", "product_id", "license"] as const).map((key) => (
                <Field key={key} label={key.replace("_", " ")}>
                  <input className={INPUT} value={provenance[key]}
                    onChange={(e) => setProvenance({ ...provenance, [key]: e.target.value })} />
                </Field>
              ))}
            </div>
            <p className="mt-1 text-xs text-slate-500">Provenance applies to the next file only and is stored with its hash.</p>
          </details>
          {current.data_mode === "mixed" && (
            <div className="w-48">
              <Field label="Data mode of the next upload">
                <select className={INPUT} value={mode} onChange={(e) => setMode(e.target.value as DataMode)}>
                  <option value="">mixed</option>
                  <option value="synthetic">synthetic</option>
                  <option value="real">real</option>
                </select>
              </Field>
            </div>
          )}
        </div>
        {notice && <p role="status" className="mt-2 text-[13px] text-emerald-700">{notice}</p>}
        {error && <div className="mt-2"><Problem error={error} /></div>}
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        {SOURCES.map((source) => (
          <SourceCard key={source.key} source={source} current={current} busy={busy}
            stored={assets.filter((a) => a.kind === source.kind)}
            onUpload={(input) => upload(source.kind, source.title, input)} />
        ))}
      </div>

      <Card testid="asset-slick_geojson" tone={slicks.length ? "good" : "neutral"}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-0">
            <p className="font-display text-sm font-semibold text-slate-900">Slick outline (optional)</p>
            <p className="text-[13px] text-slate-600">
              An outline drawn elsewhere, as GeoJSON. Usually not needed: detection or manual annotation supplies the outline, and every outline still needs review.
            </p>
          </div>
          <Badge tone={slicks.length ? "good" : "neutral"}>{slicks.length ? `${slicks.length} stored` : "missing"}</Badge>
        </div>
        <input type="file" accept=".geojson,.json" aria-label="Upload Slick GeoJSON" disabled={busy}
          className="mt-2 block w-full text-[13px] text-slate-700 file:mr-2 file:rounded-lg file:border file:border-slate-300 file:bg-white file:px-3 file:py-1 file:text-[13px] file:font-medium file:text-slate-700"
          onChange={(e) => upload("slick_geojson", "Slick outline", e.target)} />
        {slicks.map((asset) => (
          <p key={asset.id} className="mt-1 text-xs text-slate-500">
            {asset.data_mode} · {asset.provider ?? "provider not stated"} · <span className="font-mono">{shortHash(asset.sha256)}</span>
          </p>
        ))}
      </Card>
    </div>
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
      <Section title="Review observation" testid="slick-panel-empty">
        <p className="text-xs text-slate-500">
          No observation yet. Send a detected candidate to review, upload an outline in Data Sources, or
          use manual annotation. Nothing is accepted automatically.
        </p>
      </Section>
    );
  }
  const metrics = slick.metrics;
  return (
    <>
      {slick && (
        <Section defaultOpen={!collapsed} title="Review observation" testid="slick-panel"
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
            <p className="text-xs text-slate-500">
              Accepted means accepted for investigation, not confirmed oil.
            </p>
          </div>
        </Section>
      )}
      {notice && <p role="status" className="px-4 pb-2 text-xs text-emerald-700">{notice}</p>}
      {error && <div className="px-4 pb-2"><Problem error={error} /></div>}
    </>
  );
}
