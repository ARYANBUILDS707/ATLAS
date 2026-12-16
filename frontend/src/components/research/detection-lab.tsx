"use client";

import { useMemo, useState } from "react";

import { type Camera, type LayerData, MapView, type SarImage } from "@/components/map-view";
import { HBars } from "@/components/research/viz";
import { Badge } from "@/components/ui";
import { api, type Detection, type SarCandidate, type Slick } from "@/lib/api";
import { collectionOf, extentOf } from "@/lib/geo";

const DETECTOR_NAME: Record<string, string> = {
  classical: "Classical dark-region detector",
  classical_x1: "Multi-scale detector (experimental)",
  physics: "Physics-aware detector (experimental)",
  pretrained: "TideTrace U-Net++ (experimental)",
};

/** The accepted observation's own record: which detection and candidate it came from, if stated. */
export function observationOrigin(slick: Slick | null): { detection: string; rank: number } | null {
  const found = slick?.source.match(/candidate ([0-9a-f]{8}) #(\d+)/);
  return found ? { detection: found[1], rank: Number(found[2]) } : null;
}

type Quality = { rank: number; tier: string; reliable_fraction: number | null };

export function DetectionLab({ caseId, detection, slick, sar, picked, onPick, original }: {
  caseId: string;
  detection: Detection | null;
  slick: Slick | null;
  sar: SarImage | undefined;
  picked: number | null;
  onPick: (rank: number | null) => void;
  original?: boolean;
}) {
  const [camera, setCamera] = useState<Camera | null>(null);
  const [opacity, setOpacity] = useState(0.85);
  const candidates = useMemo<SarCandidate[]>(() => detection?.result?.candidates ?? [], [detection]);
  const origin = observationOrigin(slick);
  const accepted = detection && origin && detection.detection_id.startsWith(origin.detection) ? origin.rank : null;
  const inference = (detection?.result?.detector.inference ?? {}) as Record<string, unknown>;
  const quality = Array.isArray(inference.candidate_quality) ? (inference.candidate_quality as Quality[]) : [];
  const suitability = (inference.observation_suitability as { scene_class?: string; statement?: string } | undefined) ?? null;
  const overlay = detection?.state === "SUCCEEDED" && detection.overlay_bounds ? detection.overlay_bounds : null;

  const base = useMemo<LayerData>(() => ({
    slick: collectionOf([slick && { type: "Feature", properties: {}, geometry: slick.geometry }]),
    sar,
  }), [slick, sar]);
  const detected = useMemo<LayerData>(() => ({
    ...base,
    candidates: collectionOf(candidates.map((c) => ({
      type: "Feature", properties: { rank: c.rank, selected: c.rank === picked }, geometry: c.geometry }))),
  }), [base, candidates, picked]);
  const focus = useMemo(() => {
    const box = sar ? extentOf(sar.coordinates) : null;
    return box ? { key: `lab-${sar!.url}`, box } : null;
  }, [sar]);

  const overlayUrl = detection && overlay ? { url: api.overlayUrl(caseId, detection.detection_id), coordinates: overlay } : undefined;
  const largest = candidates.reduce<SarCandidate | null>((m, c) => (!m || c.area_m2 > m.area_m2 ? c : m), null);

  return (
    <div data-testid="detection-lab" className="flex min-h-0 flex-col">
      <div className={`grid min-h-0 flex-1 gap-2 p-2 ${original ? "" : "md:grid-cols-2"}`}>
        <div className="relative flex min-h-[260px] min-w-0 flex-col overflow-hidden rounded-lg border border-slate-200">
          <MapView data={base} fitKey="lab-original" focus={focus} camera={camera} onCamera={setCamera} hideControls label="Original radar image" testid="lab-map-original" />
        </div>
        {!original && (
          <div className="relative flex min-h-[260px] min-w-0 flex-col overflow-hidden rounded-lg border border-slate-200">
            <MapView data={{ ...detected, overlay: overlayUrl }} fitKey="lab-detected" focus={focus} camera={camera} onCamera={setCamera}
              onPickCandidate={onPick} overlayOpacity={opacity} hideControls label="Detection overlay" testid="lab-map-detected" />
          </div>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-x-5 gap-y-1 border-t border-slate-200 px-4 py-2 text-xs text-slate-600">
        <label className="flex items-center gap-2">Overlay opacity
          <input type="range" min={0} max={1} step={0.05} value={opacity} aria-label="Overlay opacity"
            onChange={(e) => setOpacity(Number(e.target.value))} className="w-28 accent-cyan-700" />
          <output className="w-8 tabular-nums">{Math.round(opacity * 100)}%</output>
        </label>
        <span className="flex items-center gap-1"><span className="h-2.5 w-3.5 rounded-sm bg-[#d95926]" />Accepted observation</span>
        <span className="flex items-center gap-1"><span className="h-2.5 w-3.5 rounded-sm bg-amber-500" />Detected candidates (unreviewed)</span>
        <span className="ml-auto">Both views move together. Select a region on the right image or in the list.</span>
      </div>
      <div data-testid="candidate-bars" className="border-t border-slate-200 px-4 py-3">
        {!detection?.result ? (
          <p className="text-[13px] text-slate-500">No detection is stored for this case yet. Run a detector to see regions.</p>
        ) : (
          <>
            <div className="mb-2 flex flex-wrap items-center gap-2 text-[13px]">
              <span className="font-semibold text-slate-900" data-testid="responsible-detector">
                {DETECTOR_NAME[detection.detector ?? ""] ?? detection.detector}
              </span>
              <Badge>{`detection ${detection.detection_id.slice(0, 8)}`}</Badge>
              {accepted && <Badge tone="good">{`Region ${accepted} accepted as the observation`}</Badge>}
              <span className="text-slate-500">Region areas, measured on the image (km²)</span>
            </div>
            <HBars testid="region-areas" onSelect={(k) => onPick(Number(k) === picked ? null : Number(k))}
              rows={candidates.slice(0, 6).map((c) => ({
                key: String(c.rank), label: `Region ${c.rank}`, selected: picked === c.rank,
                value: largest ? c.area_m2 / largest.area_m2 : null,
                tone: c.rank === accepted ? "#d95926" : "#c98500",
                text: `${(c.area_m2 / 1e6).toFixed(2)} km²`,
              }))} />
            <ul className="mt-2 space-y-0.5 text-[13px] text-slate-700">
              {candidates.slice(0, 6).map((c) => {
                const q = quality.find((x) => x.rank === c.rank);
                return (
                  <li key={c.rank} data-testid="region-row" className={picked === c.rank ? "font-medium text-slate-900" : ""}>
                    Region {c.rank}: {(c.area_m2 / 1e6).toFixed(2)} km², {c.mean_contrast_db.toFixed(1)} dB darker than the sea around it
                    {q && <> · <Badge tone={q.tier === "SUPPORTED" ? "good" : "neutral"}>{q.tier.toLowerCase()}</Badge></>}
                    {c.rank === accepted && <> · <b>accepted partial tail</b></>}
                    {accepted && c.rank !== accepted && largest && c.rank === largest.rank && <> · larger dark feature, not accepted; dark regions can be look-alikes, not confirmed oil</>}
                  </li>
                );
              })}
            </ul>
            <p data-testid="observation-quality-visual" className="mt-2 text-[13px] text-slate-700">
              Observation quality:{" "}
              <b>{!suitability || suitability.scene_class === "NOT_ASSESSED" ? "not assessed" : suitability.scene_class?.toLowerCase()}</b>
              {" "}{suitability?.statement ?? ""}
            </p>
          </>
        )}
      </div>
    </div>
  );
}
