"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import type { Schema } from "@/lib/contracts";
import type { Position } from "@/lib/driver-location";
import { baseMapStyle, defaultMapPosition } from "@/lib/map-style";
import { saveDriverLocation } from "../actions";
import { driverTool } from "../operations-actions";
import type { Map as MapLibreMap } from "maplibre-gl";

export type MapPin = { id: string; name: string; latitude: number; longitude: number; label?: string; href?: string;
  favorite?: boolean; rating?: number | null };
export function LocationButton({ nearbySearch = false }: { nearbySearch?: boolean }) {
  const router = useRouter();
  const [status, setStatus] = useState("");
  const [loading, setLoading] = useState(false);
  function locate() {
    if (!navigator.geolocation) {
      setStatus("Location is unavailable. Search for a place to continue.");
      return;
    }
    setLoading(true);
    setStatus("Finding your location…");
    navigator.geolocation.getCurrentPosition(async ({ coords }) => {
      try {
        if (!(await saveDriverLocation(coords.latitude, coords.longitude))) {
          setStatus("Location could not be saved. Try again.");
          return;
        }
        const url = new URL(window.location.href);
        if (nearbySearch && (url.searchParams.has("place") || url.searchParams.has("area") || url.searchParams.get("radius_km") === "all")) {
          url.searchParams.delete("place");
          url.searchParams.delete("area");
          if (url.searchParams.get("radius_km") === "all") url.searchParams.set("radius_km", "25");
          router.replace(`${url.pathname}${url.search}`);
        } else {
          router.refresh();
        }
        setStatus("Nearby search enabled.");
      } catch {
        setStatus("Location could not be saved. Try again.");
      } finally {
        setLoading(false);
      }
    }, () => {
      setLoading(false);
      setStatus("Location is unavailable. Search for a place to continue.");
    }, { timeout: 8000 });
  }
  return (
    <div className="locate-control">
      <button type="button" className="locate-button" onClick={locate} disabled={loading}>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src="/design/locate.svg" alt="" />
        Use my location
      </button>
      {status && <p className="muted" role="status">{status}</p>}
    </div>
  );
}

export function StationMap({ pins, locate = false, position = null, searchArea = null, tileUrl }: {
  pins: MapPin[]; locate?: boolean; position?: Position | null; searchArea?: Schema["PlaceMatch"] | null; tileUrl: string;
}) {
  const container = useRef<HTMLDivElement>(null);
  const [failed, setFailed] = useState(false);
  const [favoriteError, setFavoriteError] = useState("");
  const previousView = useRef<{ key: string; center: [number, number]; zoom: number } | null>(null);

  useEffect(() => {
    let instance: MapLibreMap | undefined;
    let mounted = true;
    const key = JSON.stringify([searchArea, position, pins.map(({ id, longitude, latitude }) => [id, longitude, latitude])]);
    const retained = previousView.current?.key === key ? previousView.current : null;
    import("maplibre-gl").then(({ Map, Marker, NavigationControl, LngLatBounds }) => {
      if (!mounted || !container.current) return;
      const first = searchArea ?? position ?? pins[0] ?? defaultMapPosition;
      instance = new Map({
        container: container.current,
        center: retained?.center ?? [first.longitude, first.latitude],
        zoom: retained?.zoom ?? 12,
        style: baseMapStyle(tileUrl),
      });
      instance.addControl(new NavigationControl({ showCompass: false }), "top-right");
      const bounds = new LngLatBounds();
      if (position) {
        const dot = document.createElement("span");
        dot.className = "driver-location-pin";
        dot.title = "Your approximate location";
        dot.setAttribute("aria-label", dot.title);
        new Marker({ element: dot }).setLngLat([position.longitude, position.latitude]).addTo(instance);
        bounds.extend([position.longitude, position.latitude]);
      }
      for (const pin of pins) {
        const group = document.createElement("div");
        group.className = "station-pin-group";
        const label = pin.href ? document.createElement("a") : document.createElement("span");
        if (label instanceof HTMLAnchorElement && pin.href) label.href = pin.href;
        label.className = "station-pin";
        const rating = pin.rating != null ? ` · ★ ${pin.rating.toFixed(1)}` : "";
        label.textContent = `${pin.label ?? pin.name}${rating}`;
        label.title = pin.name;
        label.setAttribute("aria-label", `${pin.name}${rating}`);
        group.append(label);
        if (pin.favorite !== undefined) {
          const heart = document.createElement("button");
          heart.type = "button";
          heart.className = "station-pin-favorite";
          let saved = pin.favorite;
          function updateHeart() {
            heart.textContent = saved ? "♥" : "♡";
            heart.setAttribute("aria-pressed", String(saved));
            const name = saved ? `Remove ${pin.name} from favorites` : `Save ${pin.name} to favorites`;
            heart.setAttribute("aria-label", name);
            heart.title = name;
          }
          updateHeart();
          heart.addEventListener("click", async (event) => {
            event.stopPropagation();
            heart.disabled = true;
            setFavoriteError("");
            const form = new FormData();
            form.set("id", pin.id);
            form.set("action", saved ? "unfavorite" : "favorite");
            try {
              const result = await driverTool({}, form);
              if (result.error) setFavoriteError(result.error);
              else {
                saved = !saved;
                updateHeart();
              }
            } catch {
              setFavoriteError("Could not update favorites. Try again.");
            } finally {
              heart.disabled = false;
            }
          });
          group.append(heart);
        }
        new Marker({ element: group }).setLngLat([pin.longitude, pin.latitude]).addTo(instance);
        bounds.extend([pin.longitude, pin.latitude]);
      }
      if (!retained && searchArea) {
        const { west, south, east, north } = searchArea.bounds;
        const areaBounds = new LngLatBounds([west, south], [east < west ? east + 360 : east, north]);
        instance.fitBounds(areaBounds, { padding: 48, maxZoom: 14, duration: 0 });
      } else if (!retained && pins.length + (position ? 1 : 0) > 1) {
        instance.fitBounds(bounds, { padding: 72, maxZoom: 13, duration: 0 });
      }
      setFailed(false);
    }).catch(() => { if (mounted) setFailed(true); });
    return () => {
      mounted = false;
      if (instance) {
        const center = instance.getCenter();
        previousView.current = { key, center: [center.lng, center.lat], zoom: instance.getZoom() };
        instance.remove();
      }
    };
  }, [pins, position, searchArea, tileUrl]);

  return (
    <div className="discovery-map">
      <div ref={container} className="map-canvas" aria-label={searchArea ? `Charging station map for ${searchArea.label}` : "Charging station map"} />
      {failed && <p className="map-message">Map unavailable. Use the station list to choose a charger.</p>}
      {favoriteError && <p className="map-message form-error" role="alert">{favoriteError}</p>}
      {locate && <div className="map-locate"><LocationButton nearbySearch /></div>}
    </div>
  );
}
