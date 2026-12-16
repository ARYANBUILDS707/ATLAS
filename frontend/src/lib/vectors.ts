import type { Feature, FeatureCollection } from "geojson";

import type { VectorField } from "@/lib/api";

/** Arrow lines for the map: each stored vector drawn from its grid point in the flow direction. */
export function arrowFeatures(field: VectorField | null): FeatureCollection {
  if (!field?.vectors.length || !field.max_speed) return { type: "FeatureCollection", features: [] };
  const cell = field.grid_step_deg ?? 0.25;
  const features: Feature[] = field.vectors.map(([lon, lat, u, v]) => {
    const speed = Math.hypot(u, v);
    const rel = speed / field.max_speed!;
    const length = cell * (0.2 + 0.4 * rel);
    const cos = Math.cos((lat * Math.PI) / 180) || 1;
    const dx = speed ? (u / speed) * length / cos : 0;
    const dy = speed ? (v / speed) * length : 0;
    const tip = [lon + dx, lat + dy];
    const head = (turn: number) => {
      const angle = Math.atan2(dy, dx * cos) + Math.PI + turn;
      const h = length * 0.35;
      return [tip[0] + (Math.cos(angle) * h) / cos, tip[1] + Math.sin(angle) * h];
    };
    return {
      type: "Feature",
      properties: { speed, rel },
      geometry: { type: "MultiLineString", coordinates: [[[lon, lat], tip], [head(0.45), tip, head(-0.45)]] },
    };
  });
  return { type: "FeatureCollection", features };
}

/** A point marker for SVG maps: lon/lat into a box with a fixed aspect. */
export function projector(box: [number, number, number, number], width: number, height: number, pad = 8) {
  const [minLon, minLat, maxLon, maxLat] = box;
  const cos = Math.cos((((minLat + maxLat) / 2) * Math.PI) / 180);
  const spanX = Math.max((maxLon - minLon) * cos, 1e-9);
  const spanY = Math.max(maxLat - minLat, 1e-9);
  const scale = Math.min((width - 2 * pad) / spanX, (height - 2 * pad) / spanY);
  const offX = (width - spanX * scale) / 2;
  const offY = (height - spanY * scale) / 2;
  return (lon: number, lat: number): [number, number] =>
    [offX + (lon - minLon) * cos * scale, height - offY - (lat - minLat) * scale];
}

/** Bounding box of any nested GeoJSON coordinate arrays. */
export function boxOfCoordinates(nodes: unknown[]): [number, number, number, number] | null {
  let box: [number, number, number, number] | null = null;
  const visit = (node: unknown) => {
    if (!Array.isArray(node)) return;
    if (typeof node[0] === "number") {
      const [x, y] = node as number[];
      box = box ? [Math.min(box[0], x), Math.min(box[1], y), Math.max(box[2], x), Math.max(box[3], y)] : [x, y, x, y];
    } else node.forEach(visit);
  };
  nodes.forEach(visit);
  return box;
}
