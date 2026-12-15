"use client";

import { useEffect, useState } from "react";

import { Badge, Button, Card, EmptyState, Facts, Field, INPUT, Problem, Section } from "@/components/ui";
import {
  api, type ApiError, type Asset, type Case, type Detection, type DetectorKind, type DetectorStatus,
  type SarCandidate,
} from "@/lib/api";
import { utc } from "@/lib/format";

const POLL_MS = 1000;
type Overlay = { url: string; coordinates: [number, number][] } | undefined;

const LABEL: Record<DetectorKind, string> = {
  classical: "Classical dark-region extractor (default)",
  classical_x1: "Multi-scale dark-region extractor (experimental)",
  pretrained: "Pretrained AI model (experimental)",
  physics: "Physics-aware dark-region extractor (experimental)",
};
const TITLE: Record<DetectorKind, string> = {
  classical: "Classical dark-region extractor",
  classical_x1: "Multi-scale dark-region extractor",
  pretrained: "Pretrained AI model",
  physics: "Physics-aware dark-region extractor",
};
const BLURB: Record<DetectorKind, string> = {
  classical: "Local backscatter contrast on VV. Deterministic and fast.",
  classical_x1: "Multi-scale contrast with hysteresis. Higher overlap on labelled held-out tiles, more false positives in low wind.",
  pretrained: "TideTrace U-Net++ on VV + VH. Binary oil / not oil; edge artefacts near no-data.",
  physics: "Robust local contrast on noise-retained VV with candidate quality tiers and observation suitability. Heuristic, not probabilities.",
};
type Quality = { rank: number; tier: string; reasons: string[]; reliable_fraction: number | null };

/** Plain-language evidence description of a physics-1 quality tier (D126/D127). Not a classifier. */
function evidenceLabel(q: Quality | undefined): { text: string; tone: string; title: string } | null {
  if (!q) return null;
  const why = q.reasons.length ? q.reasons.join(", ").replaceAll("_", " ").toLowerCase() : "no concern flagged";
  if (q.reliable_fraction === null) {
    // No radar noise annotation: tiers rest on contrast and edge checks only.
    return { text: "Dark candidate (quality not assessed)", tone: "text-slate-300", title: `Measurement reliability not assessed: ${why}` };
  }
  if (q.tier === "SUPPORTED") return { text: "Oil-like candidate", tone: "text-emerald-300", title: `Reliable contrast; ${why}` };
  if (q.tier === "WEAK") return { text: "Possible look-alike or weak slick", tone: "text-amber-300", title: why };
  if (q.reasons.includes("MOSTLY_NOISE_LIMITED")) return { text: "Limited observation quality", tone: "text-orange-300", title: `Mostly at the radar noise floor: ${why}` };
  return { text: "Insufficient evidence", tone: "text-orange-300", title: why };
}

const ORDER: DetectorKind[] = ["classical", "classical_x1", "physics", "pretrained"];

const show = (value: unknown): string =>
  typeof value === "object" && value !== null ? JSON.stringify(value) : String(value);

function bandCount(asset: Asset): number {
  const bands = asset.coverage?.bands;
  return typeof bands === "number" ? bands : 1;
}

export function DetectionPanel({ current, assets, onCandidates, onOverlay, onSent, selected, onSelect, collapsed = false }: {
  collapsed?: boolean;
  current: Case;
  assets: Asset[];
  onCandidates: (candidates: SarCandidate[]) => void;
  onOverlay: (overlay: Overlay) => void;
  onSent: () => void;
  selected?: number | null;
  onSelect?: (rank: number | null) => void;
}) {
  const rasters = assets.filter((a) => a.kind === "sar_geotiff");
  const [chosen, setChosen] = useState("");
  const [detectors, setDetectors] = useState<DetectorStatus[] | null>(null);
  const [kind, setKind] = useState<DetectorKind>("classical");
  const [units, setUnits] = useState("sigma0_db");
  const [water, setWater] = useState("all_water");
  const [vv, setVv] = useState("1");
  const [vh, setVh] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [detection, setDetection] = useState<Detection | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [sent, setSent] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);
  const raster = rasters.find((a) => a.id === chosen) ?? rasters.at(-1) ?? null;
  const running = detection?.state === "RUNNING" ? detection.detection_id : null;
  const status = detectors?.find((d) => d.kind === kind) ?? null;
  const bands = raster ? bandCount(raster) : 1;

  useEffect(() => {
    api.detectors().then(setDetectors).catch((problem) => setError(problem as ApiError));
  }, []);

  useEffect(() => {
    onCandidates(detection?.result?.candidates ?? []);
    onOverlay(detection?.state === "SUCCEEDED" && detection.overlay_bounds
      ? { url: api.overlayUrl(current.id, detection.detection_id), coordinates: detection.overlay_bounds }
      : undefined);
  }, [detection, onCandidates, onOverlay, current.id]);

  useEffect(() => {
    if (!running) return;
    const timer = window.setTimeout(() => {
      api.detection(current.id, running).then(setDetection).catch((problem) => {
        setError(problem as ApiError);
        setDetection(null);
      });
    }, POLL_MS);
    return () => window.clearTimeout(timer);
  }, [running, detection, current.id]);

  if (!raster) {
    return (
      <Section title="Detect possible oil spills" step={3} testid="detection-panel-empty">
        <EmptyState title="No satellite image yet">
          Upload a calibrated Sentinel-1 sigma0 GeoTIFF in step 2 to run automatic detection.
        </EmptyState>
      </Section>
    );
  }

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

  const declared = vh !== "" || kind === "pretrained" || bands > 1;
  const detect = () =>
    attempt(async () => {
      setSent([]);
      setDetection(null);
      setDetection(await api.detect(current.id, {
        sar_asset_id: raster.id, units, water, acquired_at: current.observation_time,
        detector: kind,
        polarizations: declared ? { vv: Number(vv), vh: vh === "" ? null : Number(vh) } : null,
      }));
    });

  const used = detection?.result?.detector;
  const inference = (used?.inference ?? {}) as Record<string, unknown>;
  const quality = Array.isArray(inference.candidate_quality) ? (inference.candidate_quality as Quality[]) : null;
  const suitability = (inference.observation_suitability as { scene_class?: string } | undefined)?.scene_class ?? null;
  const name = used?.kind === "pretrained" && used.model
    ? `${used.model.name} @${used.model.revision.slice(0, 7)}`
    : used ? `${used.experimental ? "experimental " : ""}classical ${used.method_id}` : "";

  // A candidate reaches an investigation only through the ordinary slick upload and review.
  const send = (candidate: SarCandidate) =>
    attempt(async () => {
      if (!detection?.detection_id) return;
      const feature = {
        type: "Feature",
        geometry: candidate.geometry,
        properties: {
          observed_at: current.observation_time,
          source: `ATLAS SAR candidate ${detection.detection_id.slice(0, 8)} #${candidate.rank}, ${name} (not confirmed oil)`,
        },
      };
      const query: Record<string, string> = { data_mode: detection.data_mode ?? current.data_mode };
      for (const key of ["provider", "product_id", "license"] as const) {
        if (detection[key]) query[key] = detection[key];
      }
      await api.upload(current.id, "slick_geojson", new Blob([JSON.stringify(feature)]), query);
      setSent((all) => [...all, candidate.rank]);
      onSent();
    });

  const bandOptions = Array.from({ length: bands }, (_, i) => String(i + 1));
  const needsVh = kind === "pretrained" && vh === "";

  return (
    <Section defaultOpen={!collapsed} title="Detect possible oil spills" step={3} testid="detection-panel"
      hint="Finds candidate dark regions in the satellite image. Every candidate is unverified and needs your review before it can be investigated.">
      <div className="space-y-2">
        <Field label="Calibrated sigma0 raster">
          <select className={INPUT} value={raster.id} onChange={(e) => { setChosen(e.target.value); setDetection(null); }}>
            {rasters.map((a) => (
              <option key={a.id} value={a.id}>{a.product_id} ({a.sha256.slice(0, 8)}, {bandCount(a)} band{bandCount(a) > 1 ? "s" : ""})</option>
            ))}
          </select>
        </Field>
        <div role="radiogroup" aria-label="Detector" data-testid="detector-choice" data-value={kind}
          className="grid grid-cols-1 gap-1.5">
          {ORDER.map((k) => {
            const s = detectors?.find((d) => d.kind === k);
            const disabled = s ? !s.available : k === "pretrained";
            return (
              <label key={k} className={`flex cursor-pointer items-start gap-2 rounded-md border p-2 text-[11px] transition-colors ${
                kind === k ? "border-cyan-600 bg-cyan-950/30" : "border-line bg-panel-2/50 hover:border-slate-500"
              } ${disabled ? "cursor-not-allowed opacity-50" : ""}`}>
                <input type="radio" name={`detector-${current.id}`} value={k} checked={kind === k}
                  disabled={disabled} className="mt-0.5 accent-cyan-500" aria-label={LABEL[k]}
                  onChange={() => { setKind(k); setDetection(null); onSelect?.(null); }} />
                <span className="min-w-0">
                  <span className="flex flex-wrap items-center gap-1.5 font-medium text-slate-100">
                    {TITLE[k]}
                    <Badge tone={k === "classical" ? "accent" : "warn"}>{k === "classical" ? "Default" : "Experimental"}</Badge>
                    {s && !s.available && <Badge tone="bad">Unavailable</Badge>}
                  </span>
                  <span className="block text-muted">{BLURB[k]}</span>
                </span>
              </label>
            );
          })}
        </div>
        {status && (
          <details data-testid="detector-status" className="space-y-1 rounded-md border border-line p-2 text-[11px]">
            <summary className="cursor-pointer text-slate-300">Detector details and evaluation</summary>
            {status.experimental && (
              <p><Badge tone="warn">Experimental</Badge> Not shown to outperform the classical default. Candidates still need analyst review.</p>
            )}
            {status.model ? (
              <Facts rows={[
                ["Model", `${status.model.name} @${status.model.revision.slice(0, 7)}`],
                ["Licence", `${status.model.licence}, ${status.model.copyright}`],
                ["Output classes", `${status.classes.join(", ")} (declared: ${status.model.classes_declared.join(", ")})`],
                ["Inputs", status.inputs],
                ["Device", status.device ?? "cpu"],
              ]} />
            ) : (
              <Facts rows={[["Method", status.method_id], ["Inputs", status.inputs]]} />
            )}
            <p className="text-amber-300" data-testid="evaluation-status">
              Scientific evaluation: {status.evaluation_status}
            </p>
            {!status.available && <p className="text-red-300">Unavailable: {status.reason}</p>}
            <p className="pt-1 text-muted">Limitations</p>
            <ul className="ml-3 list-disc">
              {status.limitations.map((l) => <li key={l}>{l}</li>)}
            </ul>
          </details>
        )}
        <div className="grid grid-cols-2 gap-2">
          <Field label="Units">
            <select className={INPUT} value={units} onChange={(e) => setUnits(e.target.value)}>
              <option value="sigma0_db">sigma0, dB</option>
              <option value="sigma0_linear">sigma0, linear</option>
            </select>
          </Field>
          <Field label="Water mask">
            <select className={INPUT} value={water} onChange={(e) => setWater(e.target.value)}>
              <option value="all_water">scene is all open water</option>
              {bands >= 2 && <option value="band_2">band 2 (1 = water)</option>}
              {bands >= 3 && <option value="band_3">band 3 (1 = water)</option>}
            </select>
          </Field>
          <Field label="VV band">
            <select className={INPUT} value={vv} onChange={(e) => setVv(e.target.value)} aria-label="VV band">
              {bandOptions.map((b) => <option key={b} value={b}>band {b}</option>)}
            </select>
          </Field>
          <Field label="VH band">
            <select className={INPUT} value={vh} onChange={(e) => setVh(e.target.value)} aria-label="VH band">
              <option value="">not supplied</option>
              {bandOptions.map((b) => <option key={b} value={b}>band {b}</option>)}
            </select>
          </Field>
        </div>
        {needsVh && (
          <p className="text-[11px] text-amber-300">The pretrained model needs a real VH band. VH is never derived from VV.</p>
        )}
        <label className="flex items-start gap-1.5 text-[11px] text-muted">
          <input type="checkbox" className="mt-0.5 accent-sky-500" checked={confirmed}
            onChange={(e) => setConfirmed(e.target.checked)} />
          The scene was acquired at the case observation time, {utc(current.observation_time)}.
        </label>
        <Button primary onClick={() => void detect()}
          disabled={busy || !confirmed || running !== null || needsVh || (status ? !status.available : true)}>
          {running ? "Detecting…" : kind === "pretrained" ? "Run pretrained model" : kind === "classical_x1" ? "Find dark regions (multi-scale)" : kind === "physics" ? "Find dark regions (physics-aware)" : "Find dark regions"}
        </Button>
        {error && <Problem error={error} />}
        {detection?.state === "FAILED" && (
          <div data-testid="detection-failed">
            <Problem error={{ message: `${LABEL[detection.detector ?? kind]} failed. ${detection.error_code}: ${detection.error_message}` }} />
            <p className="text-[11px] text-muted">No other detector was run in its place.</p>
          </div>
        )}
        {detection?.result && used && (
          <div data-testid="detection-result" className="space-y-1 text-xs">
            <Card testid="detector-used">
              <p>
                <Badge tone={used.experimental ? "warn" : "neutral"}>
                  {used.kind === "pretrained" ? "AI model, experimental" : used.experimental ? "Classical, experimental" : "Classical"}
                </Badge>{" "}
                Detector used: {name}
              </p>
              <p className="text-muted tabular-nums">
                {used.runtime_s != null && <>Runtime {used.runtime_s.toFixed(1)} s · </>}
                {used.tiles != null && <>{used.tiles} tile{used.tiles > 1 ? "s" : ""} · </>}
                {used.device && <>{used.device.toUpperCase()} · </>}
                {used.peak_memory_mb != null && <>peak memory {Math.round(used.peak_memory_mb)} MB · </>}
                valid water {(detection.result.valid_fraction * 100).toFixed(0)}%
              </p>
              {used.model && (
                <p className="text-muted">
                  Classes: {used.model.classes_output.join(", ")} · look-alike class untrained
                  ({used.model.look_alike_pixels_diagnostic} pixels, diagnostic only)
                </p>
              )}
              <p className="text-amber-300">Scientific evaluation: {used.evaluation_status}</p>
              {detection.result.median_db && (
                <p className="text-muted tabular-nums">
                  Scene medians: {Object.entries(detection.result.median_db).map(([band, value]) => `${band.toUpperCase()} ${value.toFixed(1)} dB`).join(", ")}
                </p>
              )}
              {used.inference && (
                <details data-testid="inference-config">
                  <summary className="cursor-pointer text-muted">Inference configuration</summary>
                  <ul className="ml-3 list-disc break-all text-muted">
                    {Object.entries(used.inference).map(([key, value]) => (
                      <li key={key}>{key}: {show(value)}</li>
                    ))}
                  </ul>
                </details>
              )}
            </Card>
            {detection.result.warnings.map((w) => (
              <p key={w} data-testid="detection-warning" className="text-amber-300">Warning: {w}</p>
            ))}
            <p className="text-amber-300">{detection.result.semantics}</p>
            {!detection.result.candidates.length && (
              <EmptyState title="No candidate found">
                The detector marked no region above its fixed thresholds. Faint, thin slicks can be
                missed; manual annotation (step 6) is available as a fallback.
              </EmptyState>
            )}
            {suitability && (
              <p data-testid="observation-quality" className="text-slate-300">
                Observation quality: <strong>{suitability === "NOT_ASSESSED" ? "not assessed (no radar noise annotation in this image)" : suitability.toLowerCase()}</strong>
              </p>
            )}
            {!!detection.result.candidates.length && (
              <table className="w-full whitespace-nowrap text-[11px] tabular-nums" data-testid="sar-candidates">
                <caption className="pb-1 text-left text-muted">
                  {detection.result.candidates.length} candidate region(s), unreviewed. Select to highlight on the map.
                </caption>
                <thead className="text-left text-muted">
                  <tr><th className="font-normal">#</th><th className="font-normal">Area</th>
                    <th className="font-normal">Contrast</th>
                    {quality && <th className="font-normal">Evidence</th>}<th /></tr>
                </thead>
                <tbody>
                  {detection.result.candidates.map((c) => (
                    <tr key={c.rank} aria-selected={selected === c.rank}
                      onClick={() => onSelect?.(selected === c.rank ? null : c.rank)}
                      className={`cursor-pointer border-t border-line ${selected === c.rank ? "bg-amber-950/40" : "hover:bg-slate-800/50"}`}>
                      <td className="py-1">{c.rank}</td>
                      <td>
                        {(c.area_m2 / 1e6).toFixed(2)} km²
                        {c.touches_invalid_edge && <span title="touches no-data or the raster edge" className="ml-1 text-amber-300">⚠ edge</span>}
                      </td>
                      <td>{c.mean_contrast_db.toFixed(1)} dB{c.mean_probability != null && <> · p {c.mean_probability.toFixed(2)}</>}</td>
                      {quality && (() => {
                        const label = evidenceLabel(quality.find((q) => q.rank === c.rank));
                        return <td data-testid="candidate-evidence" title={label?.title} className={label?.tone}>{label?.text ?? "–"}</td>;
                      })()}
                      <td className="text-right">
                        <Button disabled={busy || sent.includes(c.rank)} className="!px-1.5 text-[11px]"
                          onClick={(e) => { e.stopPropagation(); void send(c); }}>
                          {sent.includes(c.rank) ? "Sent" : "Send to review"}
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}
      </div>
    </Section>
  );
}
