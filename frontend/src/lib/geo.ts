import type { Feature, FeatureCollection } from "geojson";

export const collectionOf = (features: (Feature | null | undefined)[]): FeatureCollection => ({
  type: "FeatureCollection",
  features: features.filter((f): f is Feature => !!f?.geometry),
});

/** [minLon, minLat, maxLon, maxLat] of a list of [lon, lat] points. */
export function extentOf(points: number[][]): [number, number, number, number] | null {
  if (!points.length) return null;
  const lons = points.map((p) => p[0]), lats = points.map((p) => p[1]);
  return [Math.min(...lons), Math.min(...lats), Math.max(...lons), Math.max(...lats)];
}
