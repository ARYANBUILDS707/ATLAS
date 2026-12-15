"use client";

import "maplibre-gl/dist/maplibre-gl.css";

import type { FeatureCollection } from "geojson";
import type { GeoJSONSource, Map as MapLibreMap, StyleSpecification } from "maplibre-gl";
import { useEffect, useRef, useState } from "react";

import { BASEMAPS } from "@/components/map-view";

export interface Site {
  id: string;
  title: string;
  kind: "real" | "synthetic";
  box: [number, number, number, number];
}

const OFFLINE = process.env.NEXT_PUBLIC_ATLAS_BASEMAP === "neutral";

/** Observation footprints of stored investigations on a light map. Click selects. */
export function SitesMap({ sites, selected, onSelect }: {
  sites: Site[];
  selected: string | null;
  onSelect: (id: string) => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  const map = useRef<MapLibreMap | null>(null);
  const [ready, setReady] = useState(false);
  const pick = useRef(onSelect);
  useEffect(() => {
    pick.current = onSelect;
  }, [onSelect]);

  useEffect(() => {
    let disposed = false;
    import("maplibre-gl").then((maplibre) => {
      if (disposed || !container.current) return;
      const style: StyleSpecification = {
        version: 8,
        sources: {
          ...(OFFLINE ? {} : { osm: { type: "raster", tiles: [...BASEMAPS.osm.tiles], tileSize: 256,
            attribution: BASEMAPS.osm.attribution } }),
          sites: { type: "geojson", data: { type: "FeatureCollection", features: [] } },
          points: { type: "geojson", data: { type: "FeatureCollection", features: [] } },
        },
        layers: [
          { id: "bg", type: "background", paint: { "background-color": "#dbe7f0" } },
          ...(OFFLINE ? [] : [{ id: "osm", type: "raster" as const, source: "osm", paint: { "raster-saturation": -0.6 } }]),
          { id: "site-fill", type: "fill", source: "sites", paint: {
            "fill-color": ["case", ["==", ["get", "kind"], "real"], "#0f766e", "#7c3aed"],
            "fill-opacity": ["case", ["get", "selected"], 0.35, 0.15] } },
          { id: "site-line", type: "line", source: "sites", paint: {
            "line-color": ["case", ["==", ["get", "kind"], "real"], "#0f766e", "#7c3aed"],
            "line-width": ["case", ["get", "selected"], 3, 1.5] } },
          { id: "site-point", type: "circle", source: "points", paint: {
            "circle-radius": ["case", ["get", "selected"], 9, 6],
            "circle-color": ["case", ["==", ["get", "kind"], "real"], "#0f766e", "#7c3aed"],
            "circle-stroke-color": "#ffffff", "circle-stroke-width": 2 } },
        ],
      };
      const instance = new maplibre.Map({ container: container.current, style, center: [-90, 25], zoom: 2,
        attributionControl: { compact: true } });
      instance.addControl(new maplibre.NavigationControl({ showCompass: false }), "top-right");
      for (const layer of ["site-fill", "site-point"]) {
        instance.on("click", layer, (e) => {
          const id = e.features?.[0]?.properties?.id;
          if (id) pick.current(String(id));
        });
        instance.on("mouseenter", layer, () => { instance.getCanvas().style.cursor = "pointer"; });
        instance.on("mouseleave", layer, () => { instance.getCanvas().style.cursor = ""; });
      }
      instance.on("load", () => setReady(true));
      map.current = instance;
    });
    return () => {
      disposed = true;
      map.current?.remove();
      map.current = null;
    };
  }, []);

  useEffect(() => {
    const m = map.current;
    if (!ready || !m) return;
    const polygons: FeatureCollection = { type: "FeatureCollection", features: sites.map((s) => ({
      type: "Feature", properties: { id: s.id, kind: s.kind, selected: s.id === selected },
      geometry: { type: "Polygon", coordinates: [[[s.box[0], s.box[1]], [s.box[2], s.box[1]],
        [s.box[2], s.box[3]], [s.box[0], s.box[3]], [s.box[0], s.box[1]]]] },
    })) };
    const points: FeatureCollection = { type: "FeatureCollection", features: sites.map((s) => ({
      type: "Feature", properties: { id: s.id, kind: s.kind, selected: s.id === selected },
      geometry: { type: "Point", coordinates: [(s.box[0] + s.box[2]) / 2, (s.box[1] + s.box[3]) / 2] },
    })) };
    (m.getSource("sites") as GeoJSONSource).setData(polygons);
    (m.getSource("points") as GeoJSONSource).setData(points);
    const chosen = sites.find((s) => s.id === selected);
    const all = chosen ? [chosen] : sites;
    if (all.length) {
      const box: [number, number, number, number] = [
        Math.min(...all.map((s) => s.box[0])), Math.min(...all.map((s) => s.box[1])),
        Math.max(...all.map((s) => s.box[2])), Math.max(...all.map((s) => s.box[3]))];
      m.fitBounds(box, { padding: chosen ? 140 : 60, maxZoom: chosen ? 9 : 5, duration: 500 });
    }
  }, [sites, selected, ready]);

  return (
    <div className="relative h-full min-h-[420px] w-full overflow-hidden rounded-xl border border-slate-200">
      <div ref={container} data-testid="sites-map" data-state={ready ? "ready" : "loading"} className="h-full min-h-[420px] w-full" />
      <div className="pointer-events-none absolute bottom-3 left-3 rounded-lg bg-white/90 px-3 py-2 text-xs text-slate-700 shadow">
        {sites.some((s) => s.kind === "real") && <p><span className="mr-1 inline-block h-2.5 w-2.5 rounded-full bg-teal-700" />Satellite observation</p>}
        {sites.some((s) => s.kind === "synthetic") && <p><span className="mr-1 inline-block h-2.5 w-2.5 rounded-full bg-violet-600" />Synthetic demo (simulated)</p>}
        {!sites.length && <p>No observation footprints in this group.</p>}
      </div>
    </div>
  );
}
