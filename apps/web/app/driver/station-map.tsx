"use client";

import { useEffect, useRef, useState } from "react";
import type { Map as MapLibreMap } from "maplibre-gl";

export type MapPin = { id: string; name: string; latitude: number; longitude: number; label?: string; href?: string };
type Position = { latitude: number; longitude: number };
const storageKey = "chargelink-location";

function readPosition(): Position | null {
  try {
    const value = JSON.parse(sessionStorage.getItem(storageKey) ?? "null");
    return Number.isFinite(value?.latitude) && Number.isFinite(value?.longitude) ? value : null;
  } catch {
    return null;
  }
}

export function LocationButton({ onLocate }: { onLocate?: (position: Position) => void }) {
  const [status, setStatus] = useState("");
  function locate() {
    if (!navigator.geolocation) {
      setStatus("Location is unavailable. Search for a place to continue.");
      return;
    }
    setStatus("Finding your location…");
    navigator.geolocation.getCurrentPosition(({ coords }) => {
      const position = { latitude: coords.latitude, longitude: coords.longitude };
      sessionStorage.setItem(storageKey, JSON.stringify(position));
      onLocate?.(position);
      setStatus("Location enabled for this tab.");
    }, () => setStatus("Location is unavailable. Search for a place to continue."), { timeout: 8000 });
  }
  return (
    <div className="locate-control">
      <button type="button" className="locate-button" onClick={locate}>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src="/design/locate.svg" alt="" />
        Use my location
      </button>
      {status && <p className="muted" role="status">{status}</p>}
    </div>
  );
}

export function StationMap({ pins, locate = false, tileUrl }: { pins: MapPin[]; locate?: boolean; tileUrl: string }) {
  const container = useRef<HTMLDivElement>(null);
  const map = useRef<MapLibreMap>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let instance: MapLibreMap | undefined;
    let mounted = true;
    import("maplibre-gl").then(({ Map, Marker, NavigationControl, LngLatBounds }) => {
      if (!mounted || !container.current) return;
      const saved = locate ? readPosition() : null;
      const first = saved ?? pins[0] ?? { latitude: 18.5204, longitude: 73.8567 };
      instance = new Map({
        container: container.current,
        center: [first.longitude, first.latitude],
        zoom: 12,
        style: {
          version: 8,
          sources: { base: { type: "raster", tiles: [tileUrl], tileSize: 256, maxzoom: 19,
            attribution: '<a href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</a>' } },
          layers: [{ id: "base", type: "raster", source: "base" }],
        },
      });
      map.current = instance;
      instance.addControl(new NavigationControl({ showCompass: false }), "top-right");
      const bounds = new LngLatBounds();
      for (const pin of pins) {
        const label = pin.href ? document.createElement("a") : document.createElement("span");
        if (label instanceof HTMLAnchorElement && pin.href) label.href = pin.href;
        label.className = "station-pin";
        label.textContent = pin.label ?? pin.name;
        label.title = pin.name;
        label.setAttribute("aria-label", pin.name);
        new Marker({ element: label }).setLngLat([pin.longitude, pin.latitude]).addTo(instance);
        bounds.extend([pin.longitude, pin.latitude]);
      }
      if (pins.length > 1 && !saved) instance.fitBounds(bounds, { padding: 72, maxZoom: 13, duration: 0 });
    }).catch(() => { if (mounted) setFailed(true); });
    return () => {
      mounted = false;
      instance?.remove();
      map.current = null;
    };
  }, [pins, locate, tileUrl]);

  return (
    <div className="discovery-map">
      <div ref={container} className="map-canvas" aria-label="Charging station map" />
      {failed && <p className="map-message">Map unavailable. Use the station list to choose a charger.</p>}
      {locate && <div className="map-locate"><LocationButton onLocate={({ latitude, longitude }) =>
        map.current?.easeTo({ center: [longitude, latitude], zoom: 13 })
      } /></div>}
    </div>
  );
}
