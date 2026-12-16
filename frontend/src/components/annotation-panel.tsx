"use client";

import { useEffect, useState } from "react";

import { Badge, Button, Field, INPUT, Problem, Section } from "@/components/ui";
import type { SarImage } from "@/components/map-view";
import { api, type ApiError, type Asset, type Case, type SarCoverage, type SarDisplay } from "@/lib/api";
import { utc } from "@/lib/format";

export interface Annotation {
  vertices: [number, number][];
  closed: boolean;
  drawing: boolean;
}

export const NO_ANNOTATION: Annotation = { vertices: [], closed: false, drawing: false };

export function polygonOf(annotation: Annotation) {
  const ring = [...annotation.vertices, annotation.vertices[0]];
  return { type: "Polygon" as const, coordinates: [ring] };
}

// Analyst-controlled manual annotation of the stored SAR raster. Nothing here is drawn, checked
// or accepted automatically: the analyst draws, submits for review, and accepts separately.
export function AnnotationPanel({ current, assets, annotation, onAnnotation, onImage, onSent, onOpenChange }: {
  current: Case;
  assets: Asset[];
  annotation: Annotation;
  onAnnotation: (next: Annotation) => void;
  onImage: (image: SarImage | undefined) => void;
  onSent: () => void;
  onOpenChange?: (open: boolean) => void;
}) {
  const rasters = assets.filter((a) => a.kind === "sar_geotiff");
  const [chosen, setChosen] = useState("");
  const raster = rasters.find((a) => a.id === chosen) ?? rasters.at(-1) ?? null;
  const [loaded, setLoaded] = useState<{ id: string; display: SarDisplay } | null>(null);
  const [show, setShow] = useState(true);
  const [band, setBand] = useState(1);
  const [despeckle, setDespeckle] = useState(0);
  const [brightness, setBrightness] = useState(0);
  const [contrast, setContrast] = useState(0);
  const [opacity, setOpacity] = useState(1);
  const [annotator, setAnnotator] = useState("");
  const [notes, setNotes] = useState("");
  // Results belong to one exact drawing; any edit makes them stale.
  const [checked, setChecked] = useState<{ key: string; coverage: SarCoverage } | null>(null);
  const [sentKey, setSentKey] = useState<string | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const rasterId = raster?.id;
  const display = loaded && loaded.id === rasterId ? loaded.display : null;
  const drawKey = `${rasterId}|${annotation.closed}|${annotation.vertices.flat().join(",")}`;
  const coverage = checked?.key === drawKey ? checked.coverage : null;
  const submitted = sentKey === drawKey;

  useEffect(() => {
    if (!rasterId) return;
    api.sarDisplay(current.id, rasterId)
      .then((value) => setLoaded({ id: rasterId, display: value }))
      .catch((p) => setError(p as ApiError));
  }, [current.id, rasterId]);

  useEffect(() => {
    onImage(display && show && rasterId ? {
      url: api.sarImageUrl(current.id, rasterId, band, despeckle),
      coordinates: display.corners, brightness, contrast, opacity,
    } : undefined);
  }, [display, show, rasterId, band, despeckle, brightness, contrast, opacity, current.id, onImage]);

  if (!raster) return null;

  const bandName = (index: number) =>
    display?.bands.find((b) => b.index === index)?.description || `band ${index}`;
  const roles = Object.fromEntries((display?.bands ?? [])
    .filter((b) => ["VV", "VH"].includes(b.description.toUpperCase()))
    .map((b) => [b.description.toLowerCase(), b.index]));

  const feature = () => ({
    type: "Feature",
    geometry: polygonOf(annotation),
    properties: {
      observed_at: current.observation_time,
      source: `MANUAL ANNOTATION by ${annotator.trim()} on SAR ${raster.product_id ?? raster.sha256.slice(0, 12)} ` +
        `(${bandName(band)}); not an AI detection; not confirmed oil`,
      annotation: {
        method: "manual analyst annotation", annotator: annotator.trim(), notes: notes.trim() || null,
        created_at: new Date().toISOString(), crs: "EPSG:4326",
        sar_asset_id: raster.id, sar_sha256: raster.sha256, sar_product_id: raster.product_id,
        display: { band: bandName(band), despeckle_px: despeckle, brightness, contrast,
          stretch: "2nd-98th percentile, display only" },
        coverage_check: coverage,
      },
    },
  });

  const attempt = async (work: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await work();
    } catch (problem) {
      setError(problem as ApiError);
    } finally {
      setBusy(false);
    }
  };

  const check = () => attempt(async () => {
    const key = drawKey;
    const result = await api.sarCoverage(current.id, raster.id, {
      geometry: polygonOf(annotation),
      polarizations: Object.keys(roles).length ? roles : null,
    });
    setChecked({ key, coverage: result });
  });

  const download = () => {
    const blob = new Blob([JSON.stringify(feature(), null, 1)], { type: "application/geo+json" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = `manual-annotation-${current.id.slice(0, 8)}.geojson`;
    link.click();
    URL.revokeObjectURL(link.href);
  };

  // Submitting stores the polygon as a slick version awaiting review; it does not accept it.
  const submit = () => attempt(async () => {
    await api.upload(current.id, "slick_geojson", new Blob([JSON.stringify(feature())]), {
      data_mode: current.data_mode,
      provider: `analyst: ${annotator.trim()}`,
      product_id: `manual annotation of ${raster.product_id ?? raster.sha256}`,
      license: `analyst annotation; underlying SAR: ${raster.license ?? "not stated"}`,
    });
    setSentKey(drawKey);
    onSent();
  });

  const edit = (next: Partial<Annotation>) => onAnnotation({ ...annotation, ...next });
  const count = annotation.vertices.length;
  const ready = annotation.closed && count >= 3;

  return (
    <Section title="Draw the slick manually (fallback)" defaultOpen={false} testid="annotation-panel" onOpenChange={onOpenChange}
      hint="Use only when automatic detection cannot delineate a visible slick. A drawn outline is recorded as manual, never as a detection, and still needs your acceptance.">
      <div className="space-y-2 text-xs">
        <p className="text-amber-700">
          Draw the observed slick yourself. This is a manual annotation, not an AI detection, and
          submitting it does not accept it.
        </p>
        <Field label="SAR raster">
          <select className={INPUT} value={raster.id} onChange={(e) => setChosen(e.target.value)}>
            {rasters.map((a) => <option key={a.id} value={a.id}>{a.product_id} ({a.sha256.slice(0, 8)})</option>)}
          </select>
        </Field>
        <label className="flex items-center gap-1.5">
          <input type="checkbox" className="accent-sky-500" checked={show}
            onChange={(e) => setShow(e.target.checked)} /> Show SAR image on the map
        </label>
        <div className="grid grid-cols-2 gap-2">
          <Field label="Band">
            <select className={INPUT} aria-label="Display band" value={band}
              onChange={(e) => setBand(Number(e.target.value))}>
              {(display?.bands ?? [{ index: 1, description: "" }]).map((b) => (
                <option key={b.index} value={b.index}>{b.description || `band ${b.index}`}</option>
              ))}
            </select>
          </Field>
          <Field label="Speckle reduction (display only)">
            <select className={INPUT} aria-label="Speckle reduction" value={despeckle}
              onChange={(e) => setDespeckle(Number(e.target.value))}>
              <option value={0}>none</option>
              <option value={3}>3 px median</option>
              <option value={5}>5 px median</option>
            </select>
          </Field>
        </div>
        {[["Brightness", brightness, setBrightness, -0.5, 0.5],
          ["Contrast", contrast, setContrast, -0.5, 0.9],
          ["Opacity", opacity, setOpacity, 0.2, 1]].map(([label, value, set, min, max]) => (
          <label key={label as string} className="flex items-center gap-2">
            <span className="w-16 text-slate-500">{label as string}</span>
            <input type="range" aria-label={label as string} min={min as number} max={max as number}
              step={0.05} value={value as number} className="flex-1 accent-sky-500"
              onChange={(e) => (set as (v: number) => void)(Number(e.target.value))} />
            <span className="w-8 text-right tabular-nums">{(value as number).toFixed(2)}</span>
          </label>
        ))}
        <p className="text-xs text-slate-500">
          {display ? `${display.width} × ${display.height} px, ${display.crs}. ` : "Loading the raster… "}
          The image is an 8-bit display stretch; the drawing tools never change the stored data.
          Detection pixels and candidates can be shown or hidden under Layers on the map.
        </p>

        <div className="border-t border-slate-200 pt-2">
          <p className="mb-1" data-testid="annotation-status">
            {annotation.drawing ? `Drawing, ${count} points: click the map to add points; drag a point to move it.`
              : annotation.closed ? `Polygon with ${count} points.` : count ? `${count} points (open).` : "No polygon."}
          </p>
          <div className="flex flex-wrap gap-1">
            <Button onClick={() => edit({ drawing: true, closed: false })} disabled={annotation.drawing}>
              {count ? "Continue drawing" : "Start drawing"}
            </Button>
            <Button onClick={() => edit({ drawing: false, closed: true })} disabled={count < 3 || annotation.closed}>
              Finish polygon
            </Button>
            <Button onClick={() => edit({ vertices: annotation.vertices.slice(0, -1), closed: false })} disabled={!count}>
              Undo point
            </Button>
            <Button onClick={() => onAnnotation({ ...NO_ANNOTATION })} disabled={!count}>Clear</Button>
          </div>
        </div>

        <Field label="Annotator (required)">
          <input className={INPUT} aria-label="Annotator" value={annotator}
            onChange={(e) => setAnnotator(e.target.value)} />
        </Field>
        <Field label="Notes">
          <input className={INPUT} aria-label="Annotation notes" value={notes}
            onChange={(e) => setNotes(e.target.value)} />
        </Field>
        <div className="flex flex-wrap gap-1">
          <Button onClick={() => void check()} disabled={!ready || busy}>Check raster coverage</Button>
          <Button onClick={download} disabled={!ready}>Download GeoJSON</Button>
        </div>
        {coverage && (
          <p data-testid="coverage-result" className={coverage.passed ? "text-emerald-700" : "text-red-700"}>
            {coverage.passed ? "Coverage passed" : "Coverage failed"}: {coverage.valid_pixels} of {coverage.pixels} pixels
            valid ({(coverage.valid_fraction * 100).toFixed(1)}%){coverage.inside_raster ? "" : "; outside the raster"}.
          </p>
        )}
        <Button primary onClick={() => void submit()}
          disabled={!ready || !coverage?.passed || !annotator.trim() || busy || submitted}>
          Submit annotation for review
        </Button>
        {submitted && (
          <p data-testid="annotation-submitted">
            <Badge tone="warn">pending</Badge> Stored for review at {utc(current.observation_time)}.
            Review and accept or reject it in the slick panel; nothing has been accepted.
          </p>
        )}
        {error && <Problem error={error} />}
      </div>
    </Section>
  );
}
