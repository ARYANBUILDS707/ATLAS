"use client";

import { useEffect, useState } from "react";

import { Pipeline } from "@/components/research/viz";
import { Badge, Button, Card, EmptyState, Facts, Field, INPUT, Problem, Section } from "@/components/ui";
import {
  api, type ApiError, type Asset, type Case, type Detection, type DetectorKind, type DetectorStatus,
  type SarCandidate,
} from "@/lib/api";
import { utc } from "@/lib/format";

const POLL_MS = 1000;

const LABEL: Record<DetectorKind, string> = {
  classical: "Classical dark-region detector (default)",
  classical_x1: "Multi-scale detector (experimental)",
  pretrained: "TideTrace U-Net++, Pretrained AI model (experimental)",
  physics: "Physics-aware detector (experimental)",
};
const TITLE: Record<DetectorKind, string> = {
  classical: "Classical dark-region detector",
  classical_x1: "Multi-scale detector",
  pretrained: "TideTrace U-Net++ pretrained model",
  physics: "Physics-aware detector",
};
const BLURB: Record<DetectorKind, string> = {
  classical: "Marks regions clearly darker than the sea around them.",
  classical_x1: "Same idea at several scales: finds more oil, with more false alarms.",
  pretrained: "A neural network labels each pixel as oil or not oil.",
  physics: "Finds dark regions, then checks the radar could measure oil there.",
};
const PIPELINE: Record<DetectorKind, string[]> = {
  classical: ["SAR input", "contrast extraction", "candidate"],
  classical_x1: ["SAR input", "multi-scale contrast", "hysteresis", "candidate"],
  pretrained: ["SAR input", "U-Net++", "segmentation mask"],
  physics: ["SAR input", "dark-region detection", "measurement-quality assessment"],
};
type Quality = { rank: number; tier: string; reasons: string[]; reliable_fraction: number | null };

/** Plain-language evidence description of a physics-1 quality tier (D126/D127). Not a classifier. */
function evidenceLabel(q: Quality | undefined): { text: string; tone: string; title: string } | null {
  if (!q) return null;
  const why = q.reasons.length ? q.reasons.join(", ").replaceAll("_", " ").toLowerCase() : "no concern flagged";
  if (q.reliable_fraction === null) {
    // No radar noise annotation: tiers rest on contrast and edge checks only.
    return { text: "Dark candidate (quality not assessed)", tone: "text-slate-700", title: `Measurement reliability not assessed: ${why}` };
  }
  if (q.tier === "SUPPORTED") return { text: "Oil-like candidate", tone: "text-emerald-700", title: `Reliable contrast; ${why}` };
  if (q.tier === "WEAK") return { text: "Possible look-alike or weak slick", tone: "text-amber-700", title: why };
  if (q.reasons.includes("MOSTLY_NOISE_LIMITED")) return { text: "Limited observation quality", tone: "text-orange-700", title: `Mostly at the radar noise floor: ${why}` };
  return { text: "Insufficient evidence", tone: "text-orange-700", title: why };
}

const ORDER: DetectorKind[] = ["classical", "classical_x1", "physics", "pretrained"];

const show = (value: unknown): string =>
  typeof value === "object" && value !== null ? JSON.stringify(value) : String(value);

function bandCount(asset: Asset): number {
  const bands = asset.coverage?.bands;
  return typeof bands === "number" ? bands : 1;
}

export function DetectionPanel({ current, assets, onDetection, onSent, selected, onSelect, collapsed = false }: {
  collapsed?: boolean;
  current: Case;
  assets: Asset[];
  onDetection: (detection: Detection | null) => void;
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
    onDetection(detection);
  }, [detection, onDetection]);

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
      <Section title="Detect possible oil spills" testid="detection-panel-empty">
        <EmptyState title="No satellite image yet">
          Upload a calibrated Sentinel-1 sigma0 GeoTIFF in Data Sources to run automatic detection.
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
    <Section defaultOpen={!collapsed} title="Detection method" testid="detection-panel"
      hint="Choose a method, then find dark, oil-like regions. Every region is an unverified candidate: dark patches can be oil or look-alikes such as calm water, and none is accepted automatically.">
      <div className="space-y-3">
        <div role="radiogroup" aria-label="Detector" data-testid="detector-choice" data-value={kind}
          className="grid grid-cols-1 gap-2">
          {ORDER.map((k) => {
            const s = detectors?.find((d) => d.kind === k);
            const disabled = s ? !s.available : k === "pretrained";
            return (
              <label key={k} className={`flex cursor-pointer items-start gap-2 rounded-lg border p-2.5 text-[13px] transition-colors ${
                kind === k ? "border-cyan-600 bg-cyan-50/70 ring-1 ring-cyan-600" : "border-slate-200 bg-white hover:border-slate-400"
              } ${disabled ? "cursor-not-allowed opacity-50" : ""}`}>
                <input type="radio" name={`detector-${current.id}`} value={k} checked={kind === k}
                  disabled={disabled} className="mt-1 accent-cyan-700" aria-label={LABEL[k]}
                  onChange={() => { setKind(k); setDetection(null); onSelect?.(null); }} />
                <span className="min-w-0">
                  <span className="flex flex-wrap items-center gap-1.5 font-semibold text-slate-900">
                    {TITLE[k]}
                    <Badge tone={k === "classical" ? "accent" : "warn"}>{k === "classical" ? "Default" : "Experimental"}</Badge>
                    <Badge>{k === "pretrained" ? "AI model" : "Classical, not AI"}</Badge>
                    {s && !s.available && <Badge tone="bad">Unavailable</Badge>}
                  </span>
                  <span className="mt-0.5 block text-slate-600">{BLURB[k]}</span>
                  <span className="mt-1.5 block"><Pipeline steps={PIPELINE[k]} /></span>
                </span>
              </label>
            );
          })}
        </div>
        {status && (
          <details data-testid="detector-status" className="space-y-2 rounded-lg border border-slate-200 bg-slate-50/60 p-3 text-[13px]">
            <summary className="cursor-pointer font-medium text-slate-700">Method details: inputs, measured performance and limitations</summary>
            <Facts rows={[
              ["What it does", BLURB[kind]],
              ["Input requirements", status.inputs],
              ["AI-based", kind === "pretrained" ? "Yes: a neural network trained on labelled Sentinel-1 oil examples" : "No: fixed image-processing rules, deterministic"],
              ["Status", status.experimental ? "Experimental: not shown to outperform the classical default" : "Default method"],
              ...(status.model ? [
                ["Model", `${status.model.name} @${status.model.revision.slice(0, 7)}`],
                ["Licence", `${status.model.licence}, ${status.model.copyright}`],
                ["Output classes", `${status.classes.join(", ")} (declared: ${status.model.classes_declared.join(", ")})`],
                ["Device", status.device ?? "cpu"],
              ] as [string, string][] : [["Method", status.method_id] as [string, string]]),
            ]} />
            <p data-testid="evaluation-status" className="rounded-md bg-amber-50 px-2 py-1.5 text-amber-900">
              <span className="font-medium">Known measured performance. </span>Scientific evaluation: {status.evaluation_status}
            </p>
            {!status.available && <p className="text-red-700">Unavailable: {status.reason}</p>}
            <div>
              <p className="font-medium text-slate-700">Important limitations</p>
              <ul className="ml-4 list-disc text-slate-600">
                {status.limitations.map((l) => <li key={l}>{l}</li>)}
              </ul>
            </div>
          </details>
        )}
        <details data-testid="advanced-configuration" className="rounded-lg border border-slate-200 p-3 text-[13px]">
          <summary className="cursor-pointer font-medium text-slate-700">Advanced configuration</summary>
          <p className="mt-2 text-xs text-slate-500">
            Calibration and polarisation of the stored image. Defaults suit Sentinel-1 sigma0 in dB with VV in band 1.
            The physics-aware method also reads a radar noise floor band (NESZ_VV) when the image has one; without it,
            observation quality is not assessed.
          </p>
          <div className="mt-2 grid grid-cols-2 gap-2">
            <div className="col-span-2">
              <Field label="Calibrated sigma0 raster">
                <select className={INPUT} value={raster.id} onChange={(e) => { setChosen(e.target.value); setDetection(null); }}>
                  {rasters.map((a) => (
                    <option key={a.id} value={a.id}>{a.product_id} ({a.sha256.slice(0, 8)}, {bandCount(a)} band{bandCount(a) > 1 ? "s" : ""})</option>
                  ))}
                </select>
              </Field>
            </div>
            <Field label="Calibration units">
              <select className={INPUT} value={units} onChange={(e) => setUnits(e.target.value)} aria-label="Units">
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
            <Field label="VV polarisation band">
              <select className={INPUT} value={vv} onChange={(e) => setVv(e.target.value)} aria-label="VV band">
                {bandOptions.map((b) => <option key={b} value={b}>band {b}</option>)}
              </select>
            </Field>
            <Field label="VH polarisation band">
              <select className={INPUT} value={vh} onChange={(e) => setVh(e.target.value)} aria-label="VH band">
                <option value="">not supplied</option>
                {bandOptions.map((b) => <option key={b} value={b}>band {b}</option>)}
              </select>
            </Field>
          </div>
        </details>
        {needsVh && (
          <p className="text-xs text-amber-700">The pretrained model needs a real VH band. VH is never derived from VV.</p>
        )}
        <label className="flex items-start gap-2 text-[13px] text-slate-600">
          <input type="checkbox" className="mt-0.5 accent-cyan-700" checked={confirmed}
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
            <p className="text-xs text-slate-500">No other detector was run in its place.</p>
          </div>
        )}
        {detection?.result && used && (
          <div data-testid="detection-result" className="space-y-2 text-[13px]">
            <Card testid="detector-used">
              <p>
                <Badge tone={used.experimental ? "warn" : "neutral"}>
                  {used.kind === "pretrained" ? "AI model, experimental" : used.experimental ? "Classical, experimental" : "Classical"}
                </Badge>{" "}
                Detector used: {name}
              </p>
              <p className="text-slate-500 tabular-nums">
                {used.runtime_s != null && <>Runtime {used.runtime_s.toFixed(1)} s · </>}
                {used.tiles != null && <>{used.tiles} tile{used.tiles > 1 ? "s" : ""} · </>}
                {used.device && <>{used.device.toUpperCase()} · </>}
                {used.peak_memory_mb != null && <>peak memory {Math.round(used.peak_memory_mb)} MB · </>}
                valid water {(detection.result.valid_fraction * 100).toFixed(0)}%
              </p>
              {used.model && (
                <p className="text-slate-500">
                  Classes: {used.model.classes_output.join(", ")} · look-alike class untrained
                  ({used.model.look_alike_pixels_diagnostic} pixels, diagnostic only)
                </p>
              )}
              <p className="text-amber-700">Scientific evaluation: {used.evaluation_status}</p>
              {detection.result.median_db && (
                <p className="text-slate-500 tabular-nums">
                  Scene medians: {Object.entries(detection.result.median_db).map(([band, value]) => `${band.toUpperCase()} ${value.toFixed(1)} dB`).join(", ")}
                </p>
              )}
              {used.inference && (
                <details data-testid="inference-config">
                  <summary className="cursor-pointer text-slate-500">Inference configuration</summary>
                  <ul className="ml-3 list-disc break-all text-slate-500">
                    {Object.entries(used.inference).map(([key, value]) => (
                      <li key={key}>{key}: {show(value)}</li>
                    ))}
                  </ul>
                </details>
              )}
            </Card>
            {detection.result.warnings.map((w) => (
              <p key={w} data-testid="detection-warning" className="text-amber-700">Warning: {w}</p>
            ))}
            <p className="text-amber-700">{detection.result.semantics}</p>
            {!detection.result.candidates.length && (
              <EmptyState title="No candidate found">
                The detector marked no region above its fixed thresholds. Faint, thin slicks can be
                missed; manual annotation below is available as a fallback.
              </EmptyState>
            )}
            {suitability && (
              <p data-testid="observation-quality" className="text-slate-700">
                Observation quality: <strong>{suitability === "NOT_ASSESSED" ? "not assessed (no radar noise annotation in this image)" : suitability.toLowerCase()}</strong>
              </p>
            )}
            {!!detection.result.candidates.length && (
              <div className="overflow-x-auto"><table className="w-full whitespace-nowrap text-[13px] tabular-nums" data-testid="sar-candidates">
                <caption className="pb-1 text-left text-slate-600">
                  {detection.result.candidates.length} candidate region(s), unreviewed. Select one to highlight it on the map; area and contrast are measured on the image.
                </caption>
                <thead className="text-left text-slate-500">
                  <tr><th className="font-normal">#</th><th className="font-normal">Area</th>
                    <th className="font-normal">Contrast</th>
                    {quality && <th className="font-normal">Evidence</th>}<th /></tr>
                </thead>
                <tbody>
                  {detection.result.candidates.map((c) => (
                    <tr key={c.rank} aria-selected={selected === c.rank}
                      onClick={() => onSelect?.(selected === c.rank ? null : c.rank)}
                      className={`cursor-pointer border-t border-slate-200 ${selected === c.rank ? "bg-amber-50" : "hover:bg-slate-50"}`}>
                      <td className="py-1">{c.rank}</td>
                      <td>
                        {(c.area_m2 / 1e6).toFixed(2)} km²
                        {c.touches_invalid_edge && <span title="touches no-data or the raster edge" className="ml-1 text-amber-700">⚠ edge</span>}
                      </td>
                      <td>{c.mean_contrast_db.toFixed(1)} dB{c.mean_probability != null && <> · p {c.mean_probability.toFixed(2)}</>}</td>
                      {quality && (() => {
                        const label = evidenceLabel(quality.find((q) => q.rank === c.rank));
                        return <td data-testid="candidate-evidence" title={label?.title} className={label?.tone}>{label?.text ?? "–"}</td>;
                      })()}
                      <td className="text-right">
                        <Button disabled={busy || sent.includes(c.rank)} className="!px-2 !py-1 text-xs"
                          onClick={(e) => { e.stopPropagation(); void send(c); }}>
                          {sent.includes(c.rank) ? "Sent" : "Send to review"}
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table></div>
            )}
          </div>
        )}
      </div>
    </Section>
  );
}
