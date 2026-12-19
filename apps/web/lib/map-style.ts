import type { StyleSpecification } from "maplibre-gl";

export const defaultMapTileUrl = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
export const defaultMapPosition = { latitude: 18.5204, longitude: 73.8567 };

export function baseMapStyle(tileUrl: string): StyleSpecification {
  return {
    version: 8,
    sources: { base: { type: "raster", tiles: [tileUrl], tileSize: 256, maxzoom: 19,
      attribution: '<a href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</a>' } },
    layers: [{ id: "base", type: "raster", source: "base" }],
  };
}
