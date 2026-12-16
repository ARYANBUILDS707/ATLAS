"use client";

import { type ReactNode, useEffect, useState } from "react";

import { TracksSvg, VectorFieldSvg } from "@/components/research/viz";
import { Badge, Button } from "@/components/ui";
import { api, type AisTracks, type Asset, type Case, type VectorField } from "@/lib/api";
import { utc } from "@/lib/format";

function Card({ title, badge, children, footer, testid }: { title: string; badge: ReactNode; children: ReactNode; footer?: ReactNode; testid: string }) {
  return (
    <article data-testid={testid} aria-label={title} className="flex min-w-0 flex-col rounded-xl border border-slate-200 bg-white p-3">
      <header className="mb-2 flex items-center justify-between gap-2">
        <h3 className="font-display text-[15px] font-semibold text-slate-900">{title}</h3>
        {badge}
      </header>
      <div className="min-h-0 flex-1">{children}</div>
      {footer && <footer className="mt-2">{footer}</footer>}
    </article>
  );
}

function Empty({ text }: { text: string }) {
  return <div className="flex h-[210px] items-center justify-center rounded-lg border border-dashed border-slate-300 px-4 text-center text-sm text-slate-500">{text}</div>;
}

const Stat = ({ k, v }: { k: string; v: ReactNode }) => (
  <div className="min-w-0"><dt className="text-[11px] text-slate-500">{k}</dt><dd className="truncate text-[13px] font-semibold tabular-nums text-slate-900">{v}</dd></div>
);

const spacecraft = (product: string | null) => (product && /^S1[ABCD]_/.test(product) ? `Sentinel-${product.slice(1, 3)}` : null);
const num = (v: unknown, digits = 0) => (typeof v === "number" ? v.toLocaleString("en-US", { maximumFractionDigits: digits }) : null);

/** Four visual cards of the actual loaded data. Metadata and uploads live in the Data Management drawer. */
export function DataSourcesVisual({ current, assets, onExplore, onManage }: {
  current: Case;
  assets: Asset[];
  onExplore: () => void;
  onManage: () => void;
}) {
  const sar = assets.filter((a) => a.kind === "sar_geotiff").at(-1) ?? null;
  const ais = assets.filter((a) => a.kind === "ais_csv").at(-1) ?? null;
  const forcing = assets.filter((a) => a.kind === "forcing_nc").at(-1) ?? null;
  const [tracks, setTracks] = useState<{ id: string; data: AisTracks } | null>(null);
  const [fields, setFields] = useState<{ id: string; wind: VectorField; current: VectorField } | null>(null);
  const [index, setIndex] = useState<number | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!ais) return;
    let live = true;
    api.aisTracks(current.id, ais.id).then((data) => live && setTracks({ id: ais.id, data })).catch(() => live && setFailed(true));
    return () => { live = false; };
  }, [current.id, ais]);

  const times = fields?.wind.times ?? null;
  const picked = times && index !== null ? times[Math.min(index, times.length - 1)] : null;
  useEffect(() => {
    if (!forcing) return;
    let live = true;
    // Start at the stored time nearest the observation; later picks follow the slider.
    Promise.all([
      api.vectors(current.id, forcing.id, "wind", picked ?? current.observation_time),
      api.vectors(current.id, forcing.id, "current", picked ?? current.observation_time),
    ]).then(([wind, cur]) => live && setFields({ id: forcing.id, wind, current: cur })).catch(() => live && setFailed(true));
    return () => { live = false; };
  }, [current.id, current.observation_time, forcing, picked]);

  const c = (sar?.coverage ?? {}) as Record<string, unknown>;
  const a = (ais?.coverage ?? {}) as Record<string, unknown>;
  const mine = fields && forcing && fields.id === forcing.id ? fields : null;
  const marker: [number, number] | null = (() => {
    const b = current.bounding_box;
    return b ? [(b.min_lon + b.max_lon) / 2, (b.min_lat + b.max_lat) / 2] : null;
  })();
  const slider = mine && times && times.length > 1 ? (
    <label className="flex items-center gap-2 text-xs text-slate-600">
      <input type="range" min={0} max={times.length - 1} value={Math.max(0, times.indexOf(mine.wind.time))}
        aria-label="Environmental data time" onChange={(e) => setIndex(Number(e.target.value))} className="min-w-0 flex-1 accent-cyan-700" />
      <output className="whitespace-nowrap tabular-nums font-medium text-slate-800">{utc(mine.wind.time)}</output>
    </label>
  ) : null;
  void marker;

  return (
    <div data-testid="intake-panel-visual" className="space-y-3">
      <div className="grid gap-3 lg:grid-cols-2">
        <Card testid="source-sar" title="Sentinel-1 satellite radar" badge={sar ? <Badge tone="good">Loaded</Badge> : <Badge tone="warn">Missing</Badge>}
          footer={sar && <Button onClick={onExplore} data-testid="explore-image">Explore the image</Button>}>
          {sar ? (
            <>
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={api.sarImageUrl(current.id, sar.id, 1, 3)} alt="Loaded Sentinel-1 radar image, VV band" loading="lazy"
                className="h-[210px] w-full rounded-lg bg-slate-900 object-contain" />
              <dl className="mt-2 grid grid-cols-3 gap-2">
                <Stat k="Satellite" v={spacecraft(sar.product_id) ?? "not recorded"} />
                <Stat k="Observed" v={utc(current.observation_time)} />
                <Stat k="Pixels" v={c.width ? `${num(c.width)} × ${num(c.height)} at ${num(c.pixel_width_m)} m` : "not recorded"} />
              </dl>
            </>
          ) : <Empty text="No radar image uploaded yet. Add one in Data Management." />}
        </Card>

        <Card testid="source-ais" title="AIS vessel tracking" badge={ais ? <Badge tone="good">Loaded</Badge> : <Badge tone="warn">Required</Badge>}>
          {ais ? (
            <>
              {tracks?.id === ais.id ? <TracksSvg tracks={tracks.data} testid="ais-minimap" /> : <Empty text={failed ? "Tracks could not be loaded." : "Loading recorded tracks…"} />}
              <dl className="mt-2 grid grid-cols-3 gap-2">
                <Stat k="Vessels" v={num(a.vessels) ?? tracks?.data.vessels ?? "–"} />
                <Stat k="Position reports" v={num(a.accepted) ?? num(tracks?.data.reports) ?? "–"} />
                <Stat k="Time covered" v={a.time_start ? `${String(a.time_start).slice(5, 16).replace("T", " ")} to ${String(a.time_end).slice(5, 16).replace("T", " ")}` : "–"} />
              </dl>
            </>
          ) : <Empty text="No vessel reports uploaded yet. Add them in Data Management." />}
        </Card>

        <Card testid="source-wind" title="ERA5 wind" badge={forcing ? <Badge tone="good">Loaded</Badge> : <Badge tone="warn">Required</Badge>} footer={slider}>
          {mine ? (
            <>
              <VectorFieldSvg field={mine.wind} palette={["#fde68a", "#f59e0b", "#e11d48"]} testid="wind-field" />
              <p className="mt-1 text-[13px] text-slate-700">Arrows point where the wind blows; longer and redder means stronger.</p>
            </>
          ) : <Empty text={forcing ? (failed ? "Wind could not be loaded." : "Loading wind field…") : "No wind and current file uploaded yet."} />}
        </Card>

        <Card testid="source-current" title="Copernicus Marine ocean currents" badge={forcing ? <Badge tone="good">Loaded</Badge> : <Badge tone="warn">Required</Badge>} footer={slider}>
          {mine ? (
            <>
              <VectorFieldSvg field={mine.current} palette={["#0e7490", "#22d3ee", "#ecfeff"]} testid="current-field" />
              <p className="mt-1 text-[13px] text-slate-700">Arrows show where the surface water flows; land and missing data are left blank.</p>
            </>
          ) : <Empty text={forcing ? (failed ? "Currents could not be loaded." : "Loading current field…") : "No wind and current file uploaded yet."} />}
        </Card>
      </div>
      <div className="flex justify-end">
        <Button primary onClick={onManage} data-testid="open-data-management">Data management: uploads, provenance and hashes</Button>
      </div>
    </div>
  );
}
