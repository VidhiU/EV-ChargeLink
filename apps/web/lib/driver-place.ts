import type { Schema } from "./contracts";

function inRange(value: unknown, minimum: number, maximum: number): value is number {
  return typeof value === "number" && Number.isFinite(value) && value >= minimum && value <= maximum;
}

export function readPlaceSelection(value: unknown): Schema["PlaceMatch"] | null {
  if (typeof value !== "string" || !value || value.length > 2048) return null;
  try {
    const area = JSON.parse(value) as Partial<Schema["PlaceMatch"]> | null;
    if (!area || typeof area.label !== "string" || !area.label.trim() || area.label.length > 500 ||
      !inRange(area.latitude, -90, 90) || !inRange(area.longitude, -180, 180) || typeof area.approximate !== "boolean") return null;
    const bounds = area.bounds;
    if (!bounds || !inRange(bounds.south, -90, 90) || !inRange(bounds.north, -90, 90) ||
      !inRange(bounds.west, -180, 180) || !inRange(bounds.east, -180, 180) ||
      bounds.south >= bounds.north || bounds.west === bounds.east) return null;
    return {
      label: area.label, latitude: area.latitude, longitude: area.longitude,
      bounds: { south: bounds.south, north: bounds.north, west: bounds.west, east: bounds.east },
      approximate: area.approximate, landmark: area.landmark === true,
    };
  } catch {
    return null;
  }
}
