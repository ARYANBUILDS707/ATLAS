"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import { type LayerData, MapView } from "@/components/map-view";
import { CasePicker, ErrorNote, LinkButton, Page, Panel, Primary, Secondary, Segmented, Status, TypeTag } from "@/components/product/kit";
import {
  api, type ApiError, type Detection, type DetectorKind, type DetectorStatus, type SarCandidate, type SarDisplay,
} from "@/lib/api";
import { boxOf, friendly, km2, lonLatText, useCaseBundle, useCases, useSelectedCase, utcText } from "@/lib/product";

// Rule: the evaluated default detector unless the operator chooses another integrated one.
const DEFAULT_DETECTOR: DetectorKind = "classical";
const DETECTOR_INFO: Record<DetectorKind, { name: string; kind: string; text: string }> = {
  classical: { name: "Dark-region finder (default)", kind: "Classical image analysis",
    text: "Finds regions clearly darker than the surrounding sea. Fast and predictable; partially evaluated. It misses faint slicks." },
  classical_x1: { name: "Multi-scale dark-region finder", kind: "Classical image analysis, experimental",
    text: "Looks at several scales and finds more oil on labelled test images, with more false alarms, especially in calm water." },
  physics: { name: "Noise-aware dark-region finder", kind: "Classical image analysis, experimental",
    text: "Uses the radar noise level to say how reliable each dark region is. Needs images that carry noise information for that." },
  pretrained: { name: "AI segmentation model", kind: "AI model, experimental",
    text: "A neural network trained on Sentinel-1 oil examples. Can produce false regions near image edges." },
};

type Quality = { rank: number; tier: string; reliable_fraction: number | null; reasons: string[] };

function describe(c: SarCandidate, q?: Quality) {
  const base = `${km2(c.area_m2)}, about ${c.mean_contrast_db.toFixed(1)} dB darker than the surrounding sea.`;
  if (!q || q.reliable_fraction === null) return `${base} Dark patches can be oil or look-alikes such as calm water or natural films; a reviewer decides.`;
  if (q.tier === "SUPPORTED") return `${base} The darkness is clearly measured above the radar noise. It could still be a look-alike.`;
  if (q.tier === "WEAK") return `${base} Weak contrast: it may be a look-alike or a thin slick.`;
  return `${base} Much of it is at the radar noise level, so how dark it really is cannot be measured reliably.`;
}

export function DetectionPage() {
  const { cases, assets } = useCases();
  const [caseId, setCaseId] = useSelectedCase();
  const [version, setVersion] = useState(0);
  const { bundle } = useCaseBundle(caseId, version);
  const [display, setDisplay] = useState<{ id: string; value: SarDisplay } | null>(null);
  const [detectors, setDetectors] = useState<DetectorStatus[]>([]);
  const [kind, setKind] = useState<DetectorKind>(DEFAULT_DETECTOR);
  const [detection, setDetection] = useState<Detection | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ text: string; detail: string } | null>(null);
  const [picked, setPicked] = useState<number | null>(null);
  const [focus, setFocus] = useState<{ key: string; box: [number, number, number, number] } | null>(null);
  const [notes, setNotes] = useState("");
  const [view, setView] = useState<"detected" | "original">("detected");

  const sar = bundle?.assets.filter((a) => a.kind === "sar_geotiff").at(-1) ?? null;
  useEffect(() => { api.detectors().then(setDetectors).catch(() => {}); }, []);
  useEffect(() => {
    let stale = false;
    if (!bundle || !sar) return;
    api.sarDisplay(bundle.case.id, sar.id).then((value) => !stale && setDisplay({ id: sar.id, value })).catch(() => {});
    return () => { stale = true; };
  }, [bundle, sar]);
  const shownDisplay = display && sar && display.id === sar.id ? display.value : null;
  const imageBox = useMemo(() => {
    const b = sar?.coverage?.bounds_wgs84 as number[] | undefined;
    return b?.length === 4 ? { key: `image-${sar!.id}`, box: [b[0], b[1], b[2], b[3]] as [number, number, number, number] } : null;
  }, [sar]);

  const choose = (id: string) => { setCaseId(id); setDetection(null); setPicked(null); setFocus(null); setError(null); };

  useEffect(() => {
    if (!bundle || detection?.state !== "RUNNING") return;
    const timer = window.setTimeout(() => {
      api.detection(bundle.case.id, detection.detection_id).then(setDetection).catch((e) => setError(friendly(e)));
    }, 1000);
    return () => window.clearTimeout(timer);
  }, [bundle, detection]);

  const bandIndex = useCallback((name: string) => shownDisplay?.bands.find((b) => b.description.toUpperCase() === name)?.index ?? null, [shownDisplay]);
  const run = async () => {
    if (!bundle || !sar) return;
    setBusy(true); setError(null); setDetection(null);
    try {
      setDetection(await api.detect(bundle.case.id, {
        sar_asset_id: sar.id, units: "sigma0_db", water: "all_water", acquired_at: bundle.case.observation_time,
        detector: kind, polarizations: { vv: bandIndex("VV") ?? 1, vh: bandIndex("VH") },
      }));
    } catch (e) { setError(friendly(e)); } finally { setBusy(false); }
  };
  const act = async (work: () => Promise<unknown>) => {
    setBusy(true); setError(null);
    try { await work(); setVersion((v) => v + 1); } catch (e) { setError(friendly(e as ApiError)); } finally { setBusy(false); }
  };
  const send = (c: SarCandidate) => act(async () => {
    if (!bundle || !detection) return;
    const feature = { type: "Feature", geometry: c.geometry, properties: {
      observed_at: bundle.case.observation_time,
      source: `ATLAS SAR candidate ${detection.detection_id.slice(0, 8)} #${c.rank}, ${detection.result?.method_id} (not confirmed oil)` } };
    const query: Record<string, string> = { data_mode: detection.data_mode ?? bundle.case.data_mode };
    for (const key of ["provider", "product_id", "license"] as const) if (detection[key]) query[key] = detection[key]!;
    await api.upload(bundle.case.id, "slick_geojson", new Blob([JSON.stringify(feature)]), query);
  });

  const result = detection?.state === "SUCCEEDED" ? detection.result : null;
  const inference = (result?.detector.inference ?? {}) as Record<string, unknown>;
  const quality = Array.isArray(inference.candidate_quality) ? (inference.candidate_quality as Quality[]) : [];
  const suitability = (inference.observation_suitability as { scene_class?: string } | undefined)?.scene_class;
  const slick = bundle?.slick ?? null;
  const accepted = slick?.review_status === "accepted";

  // One primary action at a time: detect -> review -> continue.
  const stage: "detect" | "send" | "review" | "continue" =
    accepted ? "continue" : slick?.review_status === "pending" ? "review" : result?.candidates.length ? "send" : "detect";

  const layers = useMemo<LayerData>(() => ({
    sar: shownDisplay && bundle && sar ? {
      url: api.sarImageUrl(bundle.case.id, sar.id, bandIndex("VV") ?? 1, shownDisplay.despeckle_px[0] ?? 0),
      coordinates: shownDisplay.corners, brightness: 0, contrast: 0, opacity: 1 } : undefined,
    overlay: view === "detected" && detection?.state === "SUCCEEDED" && detection.overlay_bounds && bundle
      ? { url: api.overlayUrl(bundle.case.id, detection.detection_id), coordinates: detection.overlay_bounds } : undefined,
    candidates: { type: "FeatureCollection", features: view === "detected" ? (result?.candidates ?? []).map((c) => ({
      type: "Feature", properties: { rank: c.rank, selected: c.rank === picked }, geometry: c.geometry })) : [] },
    slick: { type: "FeatureCollection", features: view === "detected" && slick ? [{ type: "Feature", properties: {}, geometry: slick.geometry }] : [] },
  }), [shownDisplay, bundle, sar, detection, result, picked, slick, view, bandIndex]);

  const available = detectors.filter((d) => d.available);
  const info = DETECTOR_INFO[kind];
  return (
    <Page testid="detection-page" title="Detection"
      intro="Find dark, oil-like regions in a satellite radar image, then review one. Nothing is accepted automatically."
>
      <div className="grid gap-5 grid-cols-[minmax(0,1fr)] lg:grid-cols-[380px_minmax(0,1fr)]">
        <div className="flex min-w-0 flex-col gap-4">
          <Panel title="Satellite image">
            <CasePicker cases={cases} value={caseId} onChange={choose} label="Observation"
              filter={(c) => !!assets[c.id]?.some((a) => a.kind === "sar_geotiff")} />
            {bundle && (
              <div className="mt-3 space-y-1 text-sm text-slate-600">
                <div className="flex flex-wrap items-center gap-2"><TypeTag c={bundle.case} /></div>
                <p>{utcText(bundle.case.observation_time)} · {lonLatText(imageBox?.box ?? null)}</p>
                {!sar && <p className="text-amber-700">No satellite image is stored for this investigation.</p>}
              </div>
            )}
          </Panel>
          <Panel title="Detect">
            <p className="text-sm text-slate-600">Finds regions clearly darker than the surrounding sea. Dark regions can be oil or look-alikes.</p>
            {stage === "continue" || stage === "review" || stage === "send"
              ? <Secondary className="mt-3 w-full" disabled={!sar || busy || detection?.state === "RUNNING"} onClick={() => void run()} data-testid="run-detection">
                  {detection?.state === "RUNNING" ? "Detecting…" : result ? "Run detection again" : "Detect possible oil spills"}</Secondary>
              : <Primary className="mt-3 w-full" disabled={!sar || busy || detection?.state === "RUNNING"} onClick={() => void run()} data-testid="run-detection">
                  {detection?.state === "RUNNING" ? "Detecting…" : "Detect possible oil spills"}</Primary>}
            <details className="mt-3 text-sm" data-testid="advanced-detector">
              <summary className="cursor-pointer text-slate-500">Advanced: detection method</summary>
              <label className="mt-2 block text-xs font-medium text-slate-600">Method
                <select value={kind} onChange={(e) => { setKind(e.target.value as DetectorKind); setDetection(null); }}
                  aria-label="Detection method" className="mt-1 w-full rounded-lg border border-slate-300 px-2 py-1.5 text-sm">
                  {(available.length ? available : [{ kind: DEFAULT_DETECTOR } as DetectorStatus]).map((d) => (
                    <option key={d.kind} value={d.kind}>{DETECTOR_INFO[d.kind].name}</option>))}
                </select>
              </label>
              <p className="mt-2 text-xs text-slate-600"><span className="font-semibold">{info.kind}.</span> {info.text}</p>
            </details>
            {error && <ErrorNote error={error} />}
            {detection?.state === "FAILED" && <ErrorNote error={friendly({ message: detection.error_message ?? "" })} />}
          </Panel>
          {result && (
            <Panel title="Detected regions" testid="detection-findings">
              <p className="text-sm font-medium text-slate-800" data-testid="detection-summary">
                {result.candidates.length === 0
                  ? "No region was dark enough to flag. Faint or thin slicks can be missed."
                  : `${result.candidates.length} oil-like region${result.candidates.length > 1 ? "s" : ""}, ${km2(result.candidates.reduce((s, c) => s + c.area_m2, 0))} in total`}
              </p>
              <p className="mt-1 text-xs text-slate-500">
                Observation quality: {suitability && suitability !== "NOT_ASSESSED" ? suitability.toLowerCase() : "not assessed for this image (no radar noise information)"}.
              </p>
              <ul className="mt-3 space-y-2">
                {result.candidates.map((c) => {
                  const box = boxOf(c.geometry);
                  return (
                    <li key={c.rank} data-testid="detected-region"
                      className={`rounded-lg border p-3 text-sm ${picked === c.rank ? "border-sky-400 bg-sky-50" : "border-slate-200"}`}>
                      <p className="font-semibold text-slate-900">Region {c.rank}</p>
                      <p className="mt-0.5 text-slate-600">{describe(c, quality.find((q) => q.rank === c.rank))}</p>
                      <div className="mt-2 flex flex-wrap gap-2">
                        <Secondary onClick={() => { setPicked(c.rank); if (box) setFocus({ key: `${c.rank}-${Date.now()}`, box }); }}>Zoom to region</Secondary>
                        {!slick && (stage === "send"
                          ? <Primary disabled={busy} onClick={() => void send(c)}>Send for review</Primary>
                          : <Secondary disabled={busy} onClick={() => void send(c)}>Send for review</Secondary>)}
                      </div>
                    </li>
                  );
                })}
              </ul>
            </Panel>
          )}
          <Panel title="Review" testid="review-panel">
            {!slick && <p className="text-sm text-slate-600">No region has been sent for review yet.</p>}
            {slick && (
              <div className="space-y-2 text-sm">
                <div className="flex items-center gap-2">
                  <span className="text-slate-600">Observation under review</span>
                  <Status testid="review-state" tone={accepted ? "ok" : slick.review_status === "rejected" ? "bad" : "wait"}>{accepted ? "Accepted for investigation" : slick.review_status === "rejected" ? "Rejected" : "Awaiting review"}</Status>
                </div>
                {slick.review_status === "pending" && (
                  <>
                    <textarea value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Review notes (optional)"
                      className="w-full rounded-lg border border-slate-300 p-2 text-sm" rows={2} />
                    <div className="flex gap-2">
                      <Primary disabled={busy} onClick={() => void act(() => api.review(bundle!.case.id, slick.id, "accepted", notes))}>Accept for investigation</Primary>
                      <Secondary disabled={busy} onClick={() => void act(() => api.review(bundle!.case.id, slick.id, "rejected", notes))}>Reject</Secondary>
                    </div>
                    <p className="text-xs text-slate-500">Accepting means it is worth investigating, not that it is confirmed oil.</p>
                  </>
                )}
                {accepted && (
                  <p className="rounded-lg bg-amber-50 p-2 text-xs text-amber-900" data-testid="accepted-note">
                    Accepted means a reviewer judged this dark region worth investigating. It is a possible slick, not confirmed oil,
                    and it may cover only part of the slick, for example where image noise hides the rest.
                  </p>
                )}
                {accepted && <LinkButton primary href={`/investigation?case=${bundle!.case.id}`}>Continue to investigation</LinkButton>}
              </div>
            )}
          </Panel>
        </div>
        <div className="flex h-[70vh] min-h-[480px] flex-col overflow-hidden rounded-xl border border-slate-200 bg-white lg:sticky lg:top-0 lg:h-[calc(100dvh-210px)]">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-4 py-2">
            <span className="text-sm font-semibold text-slate-800">Radar image</span>
            {result && <Segmented label="Image view" value={view} onChange={setView}
              options={[{ id: "original", label: "Original" }, { id: "detected", label: "With detected regions" }]} />}
          </div>
          <div className="flex min-h-0 flex-1 flex-col">
            <MapView data={layers} fitKey={`${caseId}-${sar?.id ?? ""}`} defaultBasemap="osm" focus={focus ?? imageBox} compact
              onPickCandidate={(rank) => setPicked(rank)} />
          </div>
        </div>
      </div>
    </Page>
  );
}
