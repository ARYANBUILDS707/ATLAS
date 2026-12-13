"use client";

import "maplibre-gl/dist/maplibre-gl.css";

import type { Feature, FeatureCollection } from "geojson";
import type { Map as MapLibreMap, StyleSpecification } from "maplibre-gl";
import { useEffect, useRef, useState } from "react";

// Lines every 10 degrees. Generated locally so the map needs no tiles, glyphs or sprites.
function graticule(): FeatureCollection {
  const line = (coordinates: [number, number][]): Feature => ({
    type: "Feature",
    properties: {},
    geometry: { type: "LineString", coordinates },
  });
  const features: Feature[] = [];
  for (let lon = -180; lon <= 180; lon += 10) features.push(line([[lon, -80], [lon, 80]]));
  for (let lat = -80; lat <= 80; lat += 10) features.push(line([[-180, lat], [180, lat]]));
  return { type: "FeatureCollection", features };
}

const STYLE: StyleSpecification = {
  version: 8,
  sources: { graticule: { type: "geojson", data: graticule() } },
  layers: [
    { id: "background", type: "background", paint: { "background-color": "#0f2233" } },
    { id: "graticule", type: "line", source: "graticule", paint: { "line-color": "#3b5a72" } },
  ],
};

type MapState = "loading" | "ready" | "error";

export function MapCanvas() {
  const container = useRef<HTMLDivElement>(null);
  const [state, setState] = useState<MapState>("loading");

  useEffect(() => {
    let cancelled = false;
    let map: MapLibreMap | undefined;

    import("maplibre-gl")
      .then(({ default: maplibre }) => {
        if (cancelled || !container.current) return;
        map = new maplibre.Map({
          container: container.current,
          style: STYLE,
          center: [72, 15],
          zoom: 3,
          attributionControl: false,
        });
        map.addControl(new maplibre.NavigationControl());
        map.once("load", () => setState("ready"));
        map.on("error", () => setState("error"));
      })
      .catch(() => {
        // Import failure or no WebGL support.
        if (!cancelled) setState("error");
      });

    return () => {
      cancelled = true;
      map?.remove();
    };
  }, []);

  return (
    <div className="relative min-h-[420px] flex-1" data-testid="map" data-state={state}>
      {/* MapLibre sets position: relative on its container, so size it explicitly. */}
      <div ref={container} className="h-full w-full" style={{ position: "absolute", inset: 0 }} />
      {state !== "ready" && (
        <p className="absolute left-3 top-3 rounded bg-slate-900/90 px-3 py-1 text-sm" role="status">
          {state === "loading" ? "Loading map…" : "The map could not be displayed."}
        </p>
      )}
    </div>
  );
}
