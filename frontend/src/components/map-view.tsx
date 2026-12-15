"use client";

import "maplibre-gl/dist/maplibre-gl.css";

import type { Feature, FeatureCollection, Geometry, Position } from "geojson";
import type {
  GeoJSONSource,
  LayerSpecification,
  Map as MapLibreMap,
  StyleSpecification,
} from "maplibre-gl";
import { useEffect, useMemo, useRef, useState } from "react";

import { Button } from "@/components/ui";

const EMPTY: FeatureCollection = { type: "FeatureCollection", features: [] };
export const COLORS = { slick: "#d95926", selected: "#199e70", simulated: "#9085e9" };

export type LayerData = Partial<Record<SourceName, FeatureCollection>> & {
  // Detection pixels as an image stretched between four lon/lat corners (display only).
  overlay?: { url: string; coordinates: [number, number][] };
  // The SAR raster itself, for manual annotation (display only).
  sar?: SarImage;
};

export interface SarImage {
  url: string;
  coordinates: [number, number][];
  brightness: number; // -1 darker .. 1 brighter
  contrast: number; // -1 .. 1
  opacity: number;
}

// Analyst drawing: a click adds a vertex; dragging a vertex moves it.
export interface Drawing {
  active: boolean;
  onAdd: (point: [number, number]) => void;
  onMove: (index: number, point: [number, number]) => void;
}

type Corners = [[number, number], [number, number], [number, number], [number, number]];
type SourceName =
  | "domain" | "density" | "regions" | "forecast" | "slick" | "tracks" | "reports"
  | "footprint" | "positions" | "candidates" | "annotation";

// Lines every 10 degrees and every degree. Generated locally: no tiles, glyphs or sprites.
function graticule(step: number): FeatureCollection {
  const line = (coordinates: Position[]): Feature => ({
    type: "Feature", properties: {}, geometry: { type: "LineString", coordinates },
  });
  const features: Feature[] = [];
  for (let lon = -180; lon <= 180; lon += step) features.push(line([[lon, -80], [lon, 80]]));
  for (let lat = -80; lat <= 80; lat += step) features.push(line([[-180, lat], [180, lat]]));
  return { type: "FeatureCollection", features };
}

const SOURCES: SourceName[] = [
  "domain", "density", "regions", "forecast", "slick", "tracks", "reports", "footprint",
  "positions", "candidates", "annotation",
];

// Typed as never: MapLibre's expression types do not survive being built by a helper.
const selected = (on: string | number, off: string | number) =>
  ["case", ["==", ["get", "selected"], true], on, off] as never;

const DATA_LAYERS: LayerSpecification[] = [
  { id: "domain", type: "line", source: "domain",
    paint: { "line-color": "#475569", "line-dasharray": [6, 4] } },
  { id: "density", type: "fill", source: "density",
    paint: {
      "fill-color": ["interpolate", ["linear"], ["get", "relative"],
        0, "#1c5cab", 0.5, "#3987e5", 1, "#cde2fb"],
      "fill-opacity": ["interpolate", ["linear"], ["get", "relative"], 0, 0.35, 1, 0.85],
      "fill-antialias": false,
    } },
  { id: "region50", type: "line", source: "regions", filter: ["==", ["get", "level"], 0.5],
    paint: { "line-color": "#f1f5f9", "line-width": 1.5 } },
  { id: "region90", type: "line", source: "regions", filter: ["==", ["get", "level"], 0.9],
    paint: { "line-color": "#f1f5f9", "line-width": 1.2, "line-dasharray": [3, 2] } },
  { id: "forecast-fill", type: "fill", source: "forecast",
    filter: ["==", ["get", "level"], 0.9],
    paint: { "fill-color": "#c98500", "fill-opacity": 0.18 } },
  { id: "forecast-line", type: "line", source: "forecast",
    paint: { "line-color": "#c98500", "line-width": 1.6, "line-dasharray": [2, 2] } },
  { id: "candidates-fill", type: "fill", source: "candidates",
    paint: { "fill-color": "#f59e0b", "fill-opacity": selected(0.35, 0.08) } },
  { id: "candidates", type: "line", source: "candidates",
    paint: { "line-color": selected("#fbbf24", "#c98500"), "line-width": selected(3, 1.5) } },
  { id: "slick-fill", type: "fill", source: "slick",
    paint: { "fill-color": COLORS.slick, "fill-opacity": 0.45 } },
  { id: "slick-line", type: "line", source: "slick",
    paint: { "line-color": COLORS.slick, "line-width": 2 } },
  { id: "tracks", type: "line", source: "tracks",
    paint: {
      "line-color": selected(COLORS.selected, "#64748b"),
      "line-width": selected(2.5, 1),
    } },
  { id: "reports", type: "circle", source: "reports",
    paint: {
      "circle-color": selected(COLORS.selected, "#64748b"),
      "circle-radius": selected(3, 1.8),
    } },
  { id: "footprint-fill", type: "fill", source: "footprint",
    paint: { "fill-color": COLORS.simulated, "fill-opacity": 0.25 } },
  { id: "footprint-line", type: "line", source: "footprint",
    paint: { "line-color": COLORS.simulated, "line-width": 2, "line-dasharray": [4, 2] } },
  { id: "annotation-fill", type: "fill", source: "annotation",
    filter: ["==", ["geometry-type"], "Polygon"],
    paint: { "fill-color": "#22d3ee", "fill-opacity": 0.15 } },
  { id: "annotation-line", type: "line", source: "annotation",
    filter: ["!=", ["geometry-type"], "Point"],
    paint: { "line-color": "#22d3ee", "line-width": 2 } },
  { id: "annotation-vertex", type: "circle", source: "annotation",
    filter: ["==", ["geometry-type"], "Point"],
    paint: { "circle-radius": 5, "circle-color": "#0b1424", "circle-stroke-color": "#22d3ee",
      "circle-stroke-width": 2 } },
  // Filled marker: a report at this time. Hollow ring: interpolated between two reports.
  { id: "positions", type: "circle", source: "positions",
    paint: {
      "circle-radius": selected(7, 4.5),
      "circle-color": ["case", ["==", ["get", "status"], "OBSERVED"],
        selected(COLORS.selected, "#cbd5e1"), "#0b1424"],
      "circle-stroke-color": selected(COLORS.selected, "#cbd5e1"),
      "circle-stroke-width": 2,
    } },
];

// Basemaps: raster tiles from public services, each shown with its required attribution.
// OpenStreetMap standard tiles (tile usage policy: light, non-bulk use with attribution); the dark
// map is the same tiles inverted for display. EOX Sentinel-2 cloudless imagery is CC BY-NC-SA 4.0:
// non-commercial use only, which fits this academic prototype. The neutral grid needs no network
// and is the fallback when tiles cannot load.
const OSM = "© OpenStreetMap contributors";
export const BASEMAPS = {
  dark: { label: "Dark nautical (OpenStreetMap)", tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"],
    attribution: OSM, size: 256 },
  osm: { label: "Street map (OpenStreetMap)", tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"],
    attribution: OSM, size: 256 },
  satellite: { label: "Satellite (EOX Sentinel-2 cloudless, non-commercial)",
    tiles: ["https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless_3857/default/g/{z}/{y}/{x}.jpg"],
    attribution: "EOxCloudless https://cloudless.eox.at by EOX IT Services GmbH (Contains modified Copernicus Sentinel data 2016), CC BY-NC-SA 4.0",
    size: 256 },
  neutral: { label: "Neutral grid (offline)", tiles: [], attribution: "", size: 256 },
} as const;
export type Basemap = keyof typeof BASEMAPS;
const TILED = ["dark", "osm", "satellite"] as const;
const DEFAULT_BASEMAP: Basemap =
  (process.env.NEXT_PUBLIC_ATLAS_BASEMAP as Basemap | undefined) ?? "dark";
const BASEMAP_PAINT = {
  // Inverted and desaturated: dark sea, light coastlines.
  dark: { "raster-brightness-min": 0.92, "raster-brightness-max": 0.08, "raster-saturation": -0.85,
    "raster-hue-rotate": 200, "raster-contrast": 0.15 },
  osm: { "raster-saturation": -0.4 },
  satellite: { "raster-brightness-max": 0.85 },
};

const STYLE: StyleSpecification = {
  version: 8,
  sources: {
    graticule: { type: "geojson", data: graticule(10) },
    fine: { type: "geojson", data: graticule(1) },
    ...Object.fromEntries(TILED.map((name) => [`basemap-${name}`, {
      type: "raster" as const, tiles: [...BASEMAPS[name].tiles], tileSize: BASEMAPS[name].size,
      attribution: BASEMAPS[name].attribution, maxzoom: name === "satellite" ? 15 : 18,
    }])),
    ...Object.fromEntries(SOURCES.map((name) => [name, { type: "geojson" as const, data: EMPTY }])),
  },
  layers: [
    { id: "background", type: "background", paint: { "background-color": "#0a1628" } },
    ...TILED.map((name) => ({
      id: `basemap-${name}`, type: "raster" as const, source: `basemap-${name}`,
      layout: { visibility: name === DEFAULT_BASEMAP ? "visible" as const : "none" as const },
      paint: BASEMAP_PAINT[name],
    })),
    { id: "fine", type: "line", source: "fine", minzoom: 6, paint: { "line-color": "#14263f", "line-opacity": 0.6 } },
    { id: "graticule", type: "line", source: "graticule", paint: { "line-color": "#24405f", "line-opacity": 0.7 } },
    ...DATA_LAYERS,
  ],
};

const TOGGLES: { name: string; label: string; layers: string[]; swatch: string }[] = [
  { name: "slick", label: "Observed slick", layers: ["slick-fill", "slick-line"], swatch: COLORS.slick },
  { name: "candidates", label: "Detected possible slicks (unreviewed)", layers: ["candidates", "candidates-fill"], swatch: "#c98500" },
  { name: "overlay", label: "Detected pixels", layers: [], swatch: "#e63c28" },
  { name: "sar", label: "Satellite radar image (display only)", layers: [], swatch: "#9ca3af" },
  { name: "annotation", label: "Manual annotation", layers: ["annotation-fill", "annotation-line", "annotation-vertex"], swatch: "#22d3ee" },
  { name: "density", label: "Possible origin (density)", layers: ["density"], swatch: "#3987e5" },
  { name: "region50", label: "Possible origin area (50%)", layers: ["region50"], swatch: "#f1f5f9" },
  { name: "region90", label: "Wider origin area (90%, dashed)", layers: ["region90"], swatch: "#94a3b8" },
  { name: "tracks", label: "Vessel tracks", layers: ["tracks"], swatch: "#64748b" },
  { name: "reports", label: "Vessel position reports", layers: ["reports"], swatch: "#64748b" },
  { name: "positions", label: "Vessel positions at selected time (ring = interpolated)", layers: ["positions"], swatch: "#cbd5e1" },
  { name: "footprint", label: "Simulated slick from tested source", layers: ["footprint-fill", "footprint-line"], swatch: COLORS.simulated },
  { name: "forecast", label: "Possible future movement (simulation)", layers: ["forecast-fill", "forecast-line"], swatch: "#c98500" },
];

function extent(data: (FeatureCollection | undefined)[]): [number, number, number, number] | null {
  let box: [number, number, number, number] | null = null;
  const visit = (node: unknown): void => {
    if (!Array.isArray(node)) return;
    if (typeof node[0] === "number") {
      const [lon, lat] = node as number[];
      box = box
        ? [Math.min(box[0], lon), Math.min(box[1], lat), Math.max(box[2], lon), Math.max(box[3], lat)]
        : [lon, lat, lon, lat];
    } else node.forEach(visit);
  };
  for (const collection of data) {
    for (const feature of collection?.features ?? []) {
      visit((feature.geometry as Exclude<Geometry, { type: "GeometryCollection" }> | null)?.coordinates);
    }
  }
  return box;
}

export function MapView({ data, fitKey, onPickVessel, onPickCandidate, drawing, defaultBasemap, focus, compact }: {
  data: LayerData;
  fitKey: string;
  onPickVessel?: (vesselId: string) => void;
  onPickCandidate?: (rank: number) => void;
  drawing?: Drawing;
  // Operator pages: a light basemap unless the environment fixes one (offline tests).
  defaultBasemap?: Basemap;
  // Zoom to a feature: [minLon, minLat, maxLon, maxLat] with a key that changes per request.
  focus?: { key: string; box: [number, number, number, number] } | null;
  // Operator pages: the layer list starts closed.
  compact?: boolean;
}) {
  const [basemap, setBasemap] = useState<Basemap>(
    process.env.NEXT_PUBLIC_ATLAS_BASEMAP ? DEFAULT_BASEMAP : defaultBasemap ?? DEFAULT_BASEMAP);
  const [tilesFailed, setTilesFailed] = useState(false);
  const [cursor, setCursor] = useState<[number, number] | null>(null);
  const pickCandidate = useRef(onPickCandidate);
  useEffect(() => {
    pickCandidate.current = onPickCandidate;
  }, [onPickCandidate]);
  const container = useRef<HTMLDivElement>(null);
  const map = useRef<MapLibreMap | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const [hidden, setHidden] = useState<string[]>([]);
  const [hover, setHover] = useState<string | null>(null);
  // null = automatic: open on tall screens, closed on short ones (CSS), so it never covers the map
  // on a laptop; the first click makes it explicit.
  const [legend, setLegend] = useState<boolean | null>(compact ? false : null);
  const toggleLegend = () =>
    setLegend((now) => !(now ?? window.matchMedia("(min-height: 850px)").matches));
  const fitted = useRef("");
  const pick = useRef(onPickVessel);
  const draw = useRef(drawing);
  const dragging = useRef<number | null>(null);

  useEffect(() => {
    pick.current = onPickVessel;
  }, [onPickVessel]);

  useEffect(() => {
    draw.current = drawing;
    if (map.current) map.current.getCanvas().style.cursor = drawing?.active ? "crosshair" : "";
  }, [drawing]);

  useEffect(() => {
    let cancelled = false;
    import("maplibre-gl")
      .then(({ default: maplibre }) => {
        if (cancelled || !container.current) return;
        const instance = new maplibre.Map({
          container: container.current, style: STYLE, center: [72, 15], zoom: 3,
          attributionControl: false, preserveDrawingBuffer: true,
        } as ConstructorParameters<typeof maplibre.Map>[0]);
        instance.addControl(new maplibre.NavigationControl());
        instance.addControl(new maplibre.ScaleControl());
        instance.addControl(new maplibre.AttributionControl({ compact: true }), "bottom-right");
        instance.once("load", () => {
          map.current = instance;
          setState("ready");
        });
        // A failure before the first load leaves no usable map; later ones are only logged.
        instance.on("error", (event) => {
          // A basemap tile that cannot load (offline, blocked) leaves the neutral grid visible.
          if ((event as { sourceId?: string }).sourceId?.startsWith("basemap-")) {
            setTilesFailed(true);
            return;
          }
          console.error(event.error);
          if (!map.current) setState("error");
        });
        const point = (e: { lngLat: { lng: number; lat: number } }): [number, number] =>
          [e.lngLat.lng, e.lngLat.lat];
        instance.on("click", (event) => {
          if (draw.current?.active && dragging.current === null) draw.current.onAdd(point(event));
        });
        instance.on("mousedown", "annotation-vertex", (event) => {
          const index = event.features?.[0]?.properties?.index;
          if (!draw.current || typeof index !== "number") return;
          event.preventDefault();
          dragging.current = index;
          instance.dragPan.disable();
        });
        instance.on("mousemove", (event) => {
          setCursor(point(event));
          if (dragging.current !== null) draw.current?.onMove(dragging.current, point(event));
        });
        instance.on("click", "candidates-fill", (event) => {
          const rank = event.features?.[0]?.properties?.rank;
          if (!draw.current?.active && typeof rank === "number") pickCandidate.current?.(rank);
        });
        instance.on("mouseup", () => {
          if (dragging.current === null) return;
          // The click that ends a drag must not also add a vertex.
          window.setTimeout(() => { dragging.current = null; }, 0);
          instance.dragPan.enable();
        });
        for (const layer of ["positions", "tracks", "reports"]) {
          instance.on("mousemove", layer, (event) => {
            instance.getCanvas().style.cursor = "pointer";
            const p = event.features?.[0]?.properties;
            setHover(p ? `${p.vessel_id}${p.status ? ` · ${String(p.status).toLowerCase()}` : ""}` : null);
          });
          instance.on("mouseleave", layer, () => {
            instance.getCanvas().style.cursor = "";
            setHover(null);
          });
          instance.on("click", layer, (event) => {
            const id = event.features?.[0]?.properties?.vessel_id;
            if (id) pick.current?.(String(id));
          });
        }
      })
      .catch(() => !cancelled && setState("error")); // import failure or no WebGL
    return () => {
      cancelled = true;
      map.current?.remove();
      map.current = null;
    };
  }, []);

  const overlay = data.overlay;
  const overlayArea = useMemo<FeatureCollection | undefined>(() => overlay && {
    type: "FeatureCollection",
    features: [{ type: "Feature", properties: {},
      geometry: { type: "Polygon", coordinates: [[...overlay.coordinates, overlay.coordinates[0]]] } }],
  }, [overlay]);

  const sarCorners = data.sar?.coordinates;
  const sarArea = useMemo<FeatureCollection | undefined>(() => sarCorners && {
    type: "FeatureCollection",
    features: [{ type: "Feature", properties: {},
      geometry: { type: "Polygon", coordinates: [[...sarCorners, sarCorners[0]]] } }],
  }, [sarCorners]);

  const fit = () => {
    // The evidence, not the much larger search domain.
    const box = extent([data.slick, data.density, data.footprint, data.forecast, data.candidates,
      overlayArea, sarArea, data.annotation]);
    if (box && map.current) map.current.fitBounds(box, { padding: 90, maxZoom: 12, duration: 0 });
  };

  useEffect(() => {
    if (state !== "ready" || !map.current) return;
    for (const name of SOURCES) {
      (map.current.getSource(name) as GeoJSONSource).setData(data[name] ?? EMPTY);
    }
  }, [data, state]);

  useEffect(() => {
    const instance = map.current;
    if (state !== "ready" || !instance) return;
    if (instance.getLayer("sar-overlay")) instance.removeLayer("sar-overlay");
    if (instance.getSource("sar-overlay")) instance.removeSource("sar-overlay");
    if (!overlay || hidden.includes("overlay")) return;
    instance.addSource("sar-overlay", {
      type: "image", url: overlay.url,
      coordinates: overlay.coordinates as [[number, number], [number, number], [number, number], [number, number]],
    });
    instance.addLayer({ id: "sar-overlay", type: "raster", source: "sar-overlay",
      paint: { "raster-opacity": 0.85, "raster-resampling": "nearest" } }, "candidates-fill");
  }, [overlay, hidden, state]);

  const sar = data.sar;
  const sarKey = sar ? `${sar.url}|${sar.coordinates.flat().join(",")}` : "";
  const sarHidden = hidden.includes("sar");
  useEffect(() => {
    const instance = map.current;
    if (state !== "ready" || !instance) return;
    if (instance.getLayer("sar-image")) instance.removeLayer("sar-image");
    if (instance.getSource("sar-image")) instance.removeSource("sar-image");
    if (!sarKey || sarHidden) return;
    const [url, corners] = sarKey.split("|");
    const flat = corners.split(",").map(Number);
    instance.addSource("sar-image", { type: "image", url,
      coordinates: [0, 1, 2, 3].map((i) => [flat[2 * i], flat[2 * i + 1]]) as Corners });
    instance.addLayer({ id: "sar-image", type: "raster", source: "sar-image",
      paint: { "raster-resampling": "nearest" } },
    instance.getLayer("sar-overlay") ? "sar-overlay" : "candidates-fill");
  }, [sarKey, sarHidden, state]);

  useEffect(() => {
    const instance = map.current;
    if (state !== "ready" || !instance || !sar || !instance.getLayer("sar-image")) return;
    // Display only: brightness and contrast change how pixels look, never their values.
    instance.setPaintProperty("sar-image", "raster-brightness-min", Math.max(0, sar.brightness));
    instance.setPaintProperty("sar-image", "raster-brightness-max", Math.min(1, 1 + sar.brightness));
    instance.setPaintProperty("sar-image", "raster-contrast", sar.contrast);
    instance.setPaintProperty("sar-image", "raster-opacity", sar.opacity);
  }, [sar, sarKey, sarHidden, state]);

  // Operator maps on a tiled basemap: no graticule lines over the street map.
  useEffect(() => {
    if (state !== "ready" || !map.current || !compact) return;
    const show = basemap === "neutral" ? "visible" : "none";
    for (const id of ["fine", "graticule"]) map.current.setLayoutProperty(id, "visibility", show);
  }, [state, compact, basemap]);

  const focused = useRef("");
  useEffect(() => {
    if (state !== "ready" || !focus || !map.current || focused.current === focus.key) return;
    map.current.fitBounds(focus.box, { padding: 120, maxZoom: 13, duration: 400 });
    focused.current = focus.key;
  }, [focus, state]);

  useEffect(() => {
    if (state !== "ready" || fitted.current === fitKey) return;
    if (focus) {  // an explicit zoom request wins over the automatic fit
      fitted.current = fitKey;
      return;
    }
    const box = extent([data.slick, data.domain, data.candidates, overlayArea, sarArea]);
    if (box && map.current) {
      map.current.fitBounds(box, { padding: 80, maxZoom: 9, duration: 0 });
      fitted.current = fitKey;
    }
  }, [fitKey, data, state, overlayArea, sarArea, focus]);

  useEffect(() => {
    if (state !== "ready" || !map.current) return;
    for (const name of TILED) {
      map.current.setLayoutProperty(`basemap-${name}`, "visibility", name === basemap ? "visible" : "none");
    }
  }, [basemap, state]);

  useEffect(() => {
    if (state !== "ready" || !map.current) return;
    for (const toggle of TOGGLES) {
      for (const layer of toggle.layers) {
        map.current.setLayoutProperty(layer, "visibility", hidden.includes(toggle.name) ? "none" : "visible");
      }
    }
  }, [hidden, state]);

  return (
    <div
      className={`relative flex-1 ${compact ? "min-h-[240px]" : "min-h-[380px]"}`}
      data-testid="map"
      data-state={state}
      data-density-cells={data.density?.features.length ?? 0}
      data-tracks={data.tracks?.features.length ?? 0}
      data-footprint={data.footprint?.features.length ?? 0}
      data-sar-overlay={data.overlay ? "shown" : "none"}
      data-sar-image={data.sar && !sarHidden ? "shown" : "none"}
      data-drawing={drawing?.active ? "on" : "off"}
      data-basemap={basemap}
    >
      {/* MapLibre sets position: relative on its container, so size it explicitly. */}
      <div ref={container} className="h-full w-full" style={{ position: "absolute", inset: 0 }} />
      {state !== "ready" && (
        <p className="absolute left-3 top-3 rounded bg-panel px-3 py-1 text-sm" role="status">
          {state === "loading" ? "Loading map…" : "The map could not be displayed."}
        </p>
      )}
      {compact && (
        <div className="absolute left-3 top-3 flex items-center gap-2 rounded-lg border border-slate-200 bg-white/95 p-1.5 text-xs shadow-sm" data-testid="map-toolbar">
          <button type="button" onClick={fit}
            className="rounded-md px-2.5 py-1.5 font-medium text-slate-700 hover:bg-slate-100">Zoom to area</button>
          <span aria-hidden className="h-5 w-px bg-slate-200" />
          <select aria-label="Basemap" value={basemap} onChange={(e) => setBasemap(e.target.value as Basemap)}
            className="rounded-md border border-slate-200 bg-white px-1.5 py-1 text-xs text-slate-700">
            {(Object.keys(BASEMAPS) as Basemap[]).map((key) => (
              <option key={key} value={key}>{BASEMAPS[key].label.replace(/ \(.*\)/, "")}</option>
            ))}
          </select>
          {tilesFailed && basemap !== "neutral" && <span role="status" className="text-amber-700">Map tiles unavailable</span>}
        </div>
      )}
      {!compact && <div className="absolute left-3 top-3 max-w-[250px] rounded-lg border border-line bg-panel/90 p-2 text-[11px] shadow-lg shadow-black/40 backdrop-blur">
        <div className="flex items-center gap-2">
          <Button onClick={toggleLegend} aria-expanded={legend ?? undefined}>Layers</Button>
          <Button onClick={fit}>Fit to case</Button>
        </div>
        <label className="mt-2 block text-muted">
          Basemap
          <select aria-label="Basemap" value={basemap} onChange={(e) => setBasemap(e.target.value as Basemap)}
            className="mt-0.5 w-full rounded-md border border-line bg-ink px-1.5 py-0.5 text-[11px] text-slate-100">
            {(Object.keys(BASEMAPS) as Basemap[]).map((key) => (
              <option key={key} value={key}>{BASEMAPS[key].label}</option>
            ))}
          </select>
        </label>
        {tilesFailed && basemap !== "neutral" && (
          <p role="status" className="mt-1 text-amber-300">Basemap tiles unavailable: neutral grid shown.</p>
        )}
        {legend !== false && (
          <ul className={`mt-1.5 space-y-0.5 ${legend === null ? "[@media(max-height:849px)]:hidden" : ""}`}>
            {TOGGLES.filter((t) =>
              (t.name !== "forecast" || !!data.forecast) &&
              (t.name !== "candidates" || !!data.candidates?.features.length) &&
              (t.name !== "overlay" || !!data.overlay) &&
              (t.name !== "sar" || !!data.sar) &&
              (t.name !== "annotation" || !!data.annotation?.features.length)).map((toggle) => (
              <li key={toggle.name}>
                <label className="flex cursor-pointer items-center gap-1.5">
                  <input
                    type="checkbox"
                    className="accent-sky-500"
                    checked={!hidden.includes(toggle.name)}
                    onChange={() =>
                      setHidden((now) =>
                        now.includes(toggle.name) ? now.filter((n) => n !== toggle.name) : [...now, toggle.name])
                    }
                  />
                  <span aria-hidden className="h-2 w-3 rounded-sm" style={{ background: toggle.swatch }} />
                  {toggle.label}
                </label>
              </li>
            ))}
            <li className="pt-1 text-muted">
              Regions are model-conditional ensemble mass, not probability or confidence.
            </li>
          </ul>
        )}
      </div>}
      {cursor && (
        <p data-testid="cursor-coordinates" className={`pointer-events-none absolute bottom-8 left-3 rounded border px-2 py-0.5 font-mono text-[11px] ${compact ? "border-slate-200 bg-white/90 text-slate-600" : "border-line bg-panel/90 text-slate-300"}`}>
          {Math.abs(cursor[1]).toFixed(4)}°{cursor[1] >= 0 ? "N" : "S"} · {Math.abs(cursor[0]).toFixed(4)}°{cursor[0] >= 0 ? "E" : "W"}
        </p>
      )}
      {hover && (
        <p className={`pointer-events-none absolute bottom-3 right-3 rounded border px-2 py-1 font-mono text-xs ${compact ? "border-slate-200 bg-white text-slate-700" : "border-line bg-panel"}`}>
          {hover}
        </p>
      )}
    </div>
  );
}
