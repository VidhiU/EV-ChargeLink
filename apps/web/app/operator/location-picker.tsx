"use client";

import { useEffect, useRef, useState } from "react";
import type { Map as MapLibreMap, Marker as MapLibreMarker } from "maplibre-gl";
import type { Schema } from "@/lib/contracts";
import { baseMapStyle, defaultMapPosition } from "@/lib/map-style";
import { findStationAddress } from "@/app/booking-actions";

type Coordinates = { latitude: string; longitude: string };

function selectedPosition({ latitude, longitude }: Coordinates) {
  const lat = Number(latitude);
  const lng = Number(longitude);
  if (!latitude || !longitude || !Number.isFinite(lat) || !Number.isFinite(lng) ||
      Math.abs(lat) > 90 || Math.abs(lng) > 180) return null;
  return { latitude: lat, longitude: lng };
}

export function StationLocationPicker({ address, publicArea, latitude, longitude, tileUrl }: {
  address?: string; publicArea?: string | null; latitude?: string; longitude?: string; tileUrl: string;
}) {
  const [streetAddress, setStreetAddress] = useState(address ?? "");
  const [coordinates, setCoordinates] = useState<Coordinates>({
    latitude: latitude ?? "", longitude: longitude ?? "",
  });
  const [matches, setMatches] = useState<Schema["AddressMatch"][]>([]);
  const [selectedMatch, setSelectedMatch] = useState<number | null>(null);
  const [searching, setSearching] = useState(false);
  const [searchStatus, setSearchStatus] = useState("");
  const searchGeneration = useRef(0);
  const container = useRef<HTMLDivElement>(null);
  const map = useRef<MapLibreMap>(null);
  const [marker, setMarker] = useState<MapLibreMarker | null>(null);
  const [failed, setFailed] = useState(false);
  const initialPosition = useRef(selectedPosition(coordinates) ?? defaultMapPosition);

  useEffect(() => {
    let mounted = true;
    let instance: MapLibreMap | undefined;
    let pin: MapLibreMarker | undefined;
    import("maplibre-gl").then(({ Map, Marker, NavigationControl }) => {
      if (!mounted || !container.current) return;
      const start = initialPosition.current;
      instance = new Map({
        container: container.current, center: [start.longitude, start.latitude], zoom: 12,
        style: baseMapStyle(tileUrl),
      });
      map.current = instance;
      instance.addControl(new NavigationControl({ showCompass: false }), "top-right");
      instance.getCanvas().style.cursor = "crosshair";
      const draggablePin = new Marker({ draggable: true, color: "#008d76" });
      pin = draggablePin;
      function update(latitude: number, longitude: number) {
        searchGeneration.current += 1;
        setSearching(false);
        setSelectedMatch(null);
        setSearchStatus("");
        setCoordinates({ latitude: latitude.toFixed(6), longitude: longitude.toFixed(6) });
      }
      instance.on("click", ({ lngLat }) => {
        const position = lngLat.wrap();
        update(position.lat, position.lng);
      });
      draggablePin.on("dragend", () => {
        const position = draggablePin.getLngLat().wrap();
        update(position.lat, position.lng);
      });
      setMarker(draggablePin);
      setFailed(false);
    }).catch(() => { if (mounted) setFailed(true); });
    return () => {
      mounted = false;
      pin?.remove();
      map.current = null;
      instance?.remove();
    };
  }, [tileUrl]);

  useEffect(() => {
    if (!map.current || !marker) return;
    const position = selectedPosition(coordinates);
    if (position) marker.setLngLat([position.longitude, position.latitude]).addTo(map.current);
    else marker.remove();
  }, [coordinates, marker]);

  function centerOnCoordinates() {
    const position = selectedPosition(coordinates);
    if (position) {
      initialPosition.current = position;
      map.current?.easeTo({ center: [position.longitude, position.latitude], zoom: 13 });
    }
  }

  function selectAddress(match: Schema["AddressMatch"], index: number) {
    setSelectedMatch(index);
    const position = { latitude: match.latitude, longitude: match.longitude };
    initialPosition.current = position;
    setCoordinates({ latitude: match.latitude.toFixed(6), longitude: match.longitude.toFixed(6) });
    map.current?.easeTo({ center: [match.longitude, match.latitude], zoom: 15 });
    setSearchStatus("Coordinates filled. Check the pin and adjust it if needed.");
  }

  function updateAddress(value: string) {
    searchGeneration.current += 1;
    setSearching(false);
    setMatches([]);
    setSelectedMatch(null);
    setSearchStatus("");
    setStreetAddress(value);
  }

  function updateCoordinate(key: keyof Coordinates, value: string) {
    searchGeneration.current += 1;
    setSearching(false);
    setSelectedMatch(null);
    setSearchStatus("");
    setCoordinates((current) => ({ ...current, [key]: value }));
  }

  async function searchAddress() {
    if (searching) return;
    const query = streetAddress.trim();
    if (query.length < 3) {
      setSearchStatus("Enter an address or landmark to search.");
      return;
    }
    const generation = ++searchGeneration.current;
    setMatches([]);
    setSelectedMatch(null);
    setSearching(true);
    setSearchStatus("Searching for the address…");
    try {
      const { results, error } = await findStationAddress(query);
      if (generation !== searchGeneration.current) return;
      if (error || !results.length) {
        setSearchStatus(error || "No address matches found. Try adding the city or use the map pin.");
        return;
      }
      setMatches(results);
      selectAddress(results[0], 0);
    } catch {
      if (generation === searchGeneration.current) setSearchStatus("Address search is unavailable. Use the map or enter coordinates manually.");
    } finally {
      if (generation === searchGeneration.current) setSearching(false);
    }
  }

  return (
    <fieldset className="form-fields">
      <legend className="field-label">Station location</legend>
      <div className="station-address-search">
        <label className="field-label">Street Address<input className="field" name="address" value={streetAddress}
          onChange={(event) => updateAddress(event.target.value)} onKeyDown={(event) => {
            if (event.key === "Enter" && !event.nativeEvent.isComposing) { event.preventDefault(); void searchAddress(); }
          }} maxLength={300} placeholder="Street, landmark, city" required /></label>
        <button className="outline-button" type="button" onClick={searchAddress} disabled={searching}>{searching ? "Searching…" : "Find on map"}</button>
      </div>
      <p className="muted address-attribution">Search uses <a href="https://github.com/komoot/photon" target="_blank" rel="noreferrer">Photon</a> and <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap</a>. For a private location, you can search a nearby landmark and edit the address afterward.</p>
      {searchStatus && <p className="muted" role="status">{searchStatus}</p>}
      {matches.length > 0 && <ul className="address-matches" aria-label="Address search results">
        {matches.map((match, index) => <li key={`${match.label}-${match.latitude}-${match.longitude}`}>
          <button className="address-match" type="button" aria-pressed={selectedMatch === index} onClick={() => selectAddress(match, index)}>
            {match.label}
          </button>
        </li>)}
      </ul>}
      <label className="field-label">Public Area<input className="field" name="public_area" defaultValue={publicArea ?? ""}
        maxLength={120} placeholder="Kothrud, Pune" required /></label>
      <p className="muted">Click the map to place a pin, drag it to adjust, or enter coordinates below.</p>
      <div className="station-location-picker">
        <div ref={container} className="map-canvas" aria-label="Select station location" />
        {failed && <p className="map-message">Map unavailable. Enter the coordinates below.</p>}
      </div>
      <div className="form-grid">
        <label className="field-label">Latitude<input className="field" name="latitude" value={coordinates.latitude}
          onChange={(event) => updateCoordinate("latitude", event.target.value)} onBlur={centerOnCoordinates}
          type="number" step="0.000001" min="-90" max="90" required /></label>
        <label className="field-label">Longitude<input className="field" name="longitude" value={coordinates.longitude}
          onChange={(event) => updateCoordinate("longitude", event.target.value)} onBlur={centerOnCoordinates}
          type="number" step="0.000001" min="-180" max="180" required /></label>
      </div>
    </fieldset>
  );
}
