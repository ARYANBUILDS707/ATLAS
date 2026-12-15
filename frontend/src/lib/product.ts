"use client";

// Shared state and plain-language helpers for the operator pages. Everything comes from the API;
// nothing here computes or changes a scientific result.
import type { FeatureCollection } from "geojson";
import { useCallback, useEffect, useState } from "react";

import {
  api, type ApiError, type Asset, type Candidate, type Case, type DecisionDetail, type Forecast,
  type Forward, type Run, type RunItem, type Slice, type SliceInfo, type Slick,
} from "@/lib/api";

const KEY = "atlas.case";

/** The selected investigation: `?case=` in the URL, else the last one used on this browser. */
export function useSelectedCase(): [string | null, (id: string | null) => void] {
  const [id, setId] = useState<string | null>(null);
  useEffect(() => {
    const fromUrl = new URLSearchParams(window.location.search).get("case");
    const chosen = fromUrl ?? window.localStorage.getItem(KEY);
    // Reading the URL is an external system, so set state in a microtask, not synchronously.
    if (chosen) queueMicrotask(() => setId(chosen));
  }, []);
  const choose = useCallback((next: string | null) => {
    setId(next);
    const url = new URL(window.location.href);
    if (next) {
      url.searchParams.set("case", next);
      window.localStorage.setItem(KEY, next);
    } else {
      url.searchParams.delete("case");
    }
    window.history.replaceState(null, "", url);
  }, []);
  return [id, choose];
}

export function useCases() {
  const [cases, setCases] = useState<Case[] | null>(null);
  const [assets, setAssets] = useState<Record<string, Asset[]>>({});
  const [error, setError] = useState<ApiError | null>(null);
  useEffect(() => {
    api.cases().then(async ({ items }) => {
      const sorted = [...items].sort((a, b) => b.created_at.localeCompare(a.created_at));
      setCases(sorted);
      const lists = await Promise.all(sorted.map((c) => api.assets(c.id).then((r) => r.items).catch(() => [])));
      setAssets(Object.fromEntries(sorted.map((c, i) => [c.id, lists[i]])));
    }).catch((e) => setError(e as ApiError));
  }, []);
  return { cases, assets, error };
}

export interface CaseBundle {
  case: Case;
  assets: Asset[];
  slick: Slick | null;
  runs: RunItem[];
}

/** One investigation and its inputs. `version` forces a reload after an action. */
export function useCaseBundle(caseId: string | null, version: number) {
  const [bundle, setBundle] = useState<CaseBundle | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  useEffect(() => {
    let stale = false;
    if (!caseId) return;
    Promise.all([api.cases(), api.assets(caseId), api.slicks(caseId), api.runs(caseId)])
      .then(([all, assets, slicks, runs]) => {
        if (stale) return;
        const found = all.items.find((c) => c.id === caseId);
        if (!found) {
          setError({ code: "not_found", message: "This investigation no longer exists." } as ApiError);
          return;
        }
        setBundle({ case: found, assets: assets.items, slick: slicks.items.at(-1) ?? null, runs: runs.items });
      })
      .catch((e) => !stale && setError(e as ApiError));
    return () => {
      stale = true;
    };
  }, [caseId, version]);
  return { bundle: bundle && bundle.case.id === caseId ? bundle : null, error };
}

export interface RunResults {
  run: Run;
  slices: SliceInfo[];
  tracks: FeatureCollection;
  candidates: Candidate[];
  forward: Forward;
  decision: DecisionDetail;
  forecast: Forecast;
}

/** A finished run, keyed by its id so nothing from another run is ever shown. */
export function useRunResults(runId: string | null) {
  const [results, setResults] = useState<RunResults | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  useEffect(() => {
    let stale = false;
    if (!runId) return;
    Promise.all([api.run(runId), api.slices(runId), api.tracks(runId), api.candidates(runId),
      api.forward(runId), api.decision(runId), api.forecast(runId)])
      .then(([run, slices, tracks, candidates, forward, decision, forecast]) => {
        if (!stale) setResults({ run, slices: slices.items, tracks, candidates: candidates.items, forward, decision, forecast });
      })
      .catch((e) => !stale && setError(e as ApiError));
    return () => {
      stale = true;
    };
  }, [runId]);
  return { results: results && results.run.id === runId ? results : null, error };
}

export function useSlice(runId: string | null, time: string | null) {
  const [slice, setSlice] = useState<{ key: string; value: Slice } | null>(null);
  useEffect(() => {
    let stale = false;
    if (!runId || !time) return;
    api.slice(runId, time).then((value) => !stale && setSlice({ key: `${runId}|${time}`, value })).catch(() => {});
    return () => {
      stale = true;
    };
  }, [runId, time]);
  return slice?.key === `${runId}|${time}` ? slice.value : null;
}

export type Box = [number, number, number, number];

/** Lon/lat bounds of the satellite image (stored coverage), else the observed slick, else the case box. */
export function footprint(c: Case, assets: Asset[] | undefined, slick?: Slick | null): Box | null {
  const sar = assets?.filter((a) => a.kind === "sar_geotiff").at(-1);
  const bounds = sar?.coverage?.bounds_wgs84 as number[] | undefined;
  if (bounds?.length === 4) return [bounds[0], bounds[1], bounds[2], bounds[3]];
  if (slick) return boxOf(slick.geometry);
  const b = c.bounding_box;
  return b ? [b.min_lon, b.min_lat, b.max_lon, b.max_lat] : null;
}

export function boxOf(geometry: unknown): Box | null {
  let box: Box | null = null;
  const visit = (node: unknown) => {
    if (!Array.isArray(node)) return;
    if (typeof node[0] === "number") {
      const [x, y] = node as number[];
      box = box ? [Math.min(box[0], x), Math.min(box[1], y), Math.max(box[2], x), Math.max(box[3], y)] : [x, y, x, y];
    } else node.forEach(visit);
  };
  visit((geometry as { coordinates?: unknown })?.coordinates);
  return box;
}

export const STAGE_TEXT: Record<string, string> = {
  backtracking: "Tracing possible origin",
  ais_correlation: "Checking vessel tracks",
  ranking: "Comparing vessels with the possible origin",
  forward_testing: "Testing possible sources",
  forecasting: "Simulating possible future movement",
  reporting: "Preparing the report",
  publishing: "Saving results",
  complete: "Complete",
};

export const DECISION_PLAIN: Record<string, { title: string; body: string }> = {
  UNKNOWN_SOURCE: {
    title: "The available evidence does not identify a specific source.",
    body: "No vessel matched the possible origin and the observed slick well enough to be singled out. The source may be a vessel without AIS, another vessel, or not a vessel at all.",
  },
  AMBIGUOUS: {
    title: "Several vessels have similar evidence.",
    body: "More than one vessel matches about equally well, so none can be singled out.",
  },
  SUPPORTED_LEADS: {
    title: "One vessel stands out as an unverified lead.",
    body: "Its track and a simulated release match the observation better than the others. This is a lead for expert follow-up, not proof of responsibility.",
  },
  BLOCKED: {
    title: "More wind and ocean-current data is needed before this investigation can run.",
    body: "The supporting data does not cover the whole time and area the slick may have drifted through.",
  },
};

export function km2(m2: number | null | undefined): string {
  return m2 == null ? "–" : `${(m2 / 1e6).toFixed(2)} km²`;
}

export function utcText(iso: string | null | undefined): string {
  return iso ? `${iso.slice(0, 16).replace("T", " ")} UTC` : "–";
}

/** Operator wording for a failed request. The technical message stays available as a detail. */
export function friendly(e: unknown): { text: string; detail: string } {
  const err = e as { code?: string; message?: string; status?: number } | null;
  const detail = [err?.code, err?.message].filter(Boolean).join(": ") || "no detail";
  const map: Record<string, string> = {
    preflight_failed: "More wind and ocean-current data is needed before this investigation can run.",
    queue_full: "Too many investigations are running. Try again in a moment.",
    not_found: "That item no longer exists. Reload the page.",
    conflict: "This was changed elsewhere. Reload the page and try again.",
  };
  if (err?.code && map[err.code]) return { text: map[err.code], detail };
  if (err?.status === 0 || /fetch|network|unreachable/i.test(err?.message ?? "")) {
    return { text: "ATLAS cannot reach its service. Check that it is running, then try again.", detail };
  }
  return { text: "Something went wrong. Try again; if it keeps happening, open Research mode for details.", detail };
}

export function lonLatText(box: [number, number, number, number] | null): string {
  if (!box) return "–";
  const lon = (box[0] + box[2]) / 2, lat = (box[1] + box[3]) / 2;
  return `${Math.abs(lat).toFixed(2)}° ${lat >= 0 ? "N" : "S"}, ${Math.abs(lon).toFixed(2)}° ${lon >= 0 ? "E" : "W"}`;
}
