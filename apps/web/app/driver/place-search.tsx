"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import type { Schema } from "@/lib/contracts";
import { findDriverPlaces } from "../booking-actions";

type Place = Schema["PlaceMatch"];

export function DriverPlaceSearch({ area, stationQuery }: { area: Place | null; stationQuery: string }) {
  const router = useRouter();
  const [draft, setDraft] = useState(area?.label ?? stationQuery);
  const [matches, setMatches] = useState<Place[]>([]);
  const [searched, setSearched] = useState("");
  const [status, setStatus] = useState("");
  const [searching, setSearching] = useState(false);
  const generation = useRef(0);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => () => {
    if (timer.current !== null) clearTimeout(timer.current);
    generation.current += 1;
  }, []);

  function cancelSearch() {
    if (timer.current !== null) clearTimeout(timer.current);
    timer.current = null;
    generation.current += 1;
  }

  async function lookup(term: string) {
    cancelSearch();
    const current = generation.current;
    setMatches([]);
    setSearched(term);
    if (term.length < 3) {
      setStatus("Enter at least three characters to find a place.");
      setSearching(false);
      return;
    }
    setSearching(true);
    setStatus("Finding places in India…");
    try {
      const result = await findDriverPlaces(term);
      if (current !== generation.current) return;
      setMatches(result.results);
      setStatus(result.error || (result.results.length ? "Select a place to update the map." : "No places found. Try adding the city name."));
    } catch {
      if (current === generation.current) setStatus("Place suggestions are temporarily unavailable. Try again.");
    } finally {
      if (current === generation.current) setSearching(false);
    }
  }

  function updateDraft(value: string) {
    cancelSearch();
    setDraft(value);
    setMatches([]);
    setSearched("");
    setStatus("");
    setSearching(false);
    const term = value.trim();
    if (term.length >= 3) timer.current = setTimeout(() => void lookup(term), 1000);
  }

  function applySearch(selection: Place | null, text = "") {
    const form = input.current?.form;
    if (!form) return;
    const params = new URLSearchParams();
    for (const [key, value] of new FormData(form)) {
      if (typeof value === "string" && value) params.set(key, value);
    }
    params.delete("area");
    params.delete("place");
    if (selection) params.set("area", JSON.stringify(selection));
    else if (text) params.set("place", text);
    cancelSearch();
    setDraft(selection?.label ?? text);
    setMatches([]);
    setSearched("");
    setStatus("");
    setSearching(false);
    router.push(`/driver?${params.toString()}`);
  }

  return <div className="driver-place-search">
    <input type="hidden" name="area" value={area ? JSON.stringify(area) : ""} />
    <input type="hidden" name="place" value={stationQuery} />
    <label className="sr-only" htmlFor="place">Search by city, area or landmark</label>
    <div className="search-row">
      <input ref={input} className="field search-field" id="place" type="search" value={draft} maxLength={120}
        autoComplete="off" placeholder="Search a city or area" aria-describedby="place-search-status"
        onChange={(event) => updateDraft(event.target.value)} onKeyDown={(event) => {
          if (event.key === "Enter" && !event.nativeEvent.isComposing) {
            event.preventDefault();
            if (!searching) void lookup(draft.trim());
          } else if (event.key === "Escape") {
            cancelSearch();
            setMatches([]);
            setSearched("");
            setStatus("");
            setSearching(false);
          }
        }} />
      <button className="green-button" type="button" disabled={searching} onClick={() => void lookup(draft.trim())}>
        {searching ? "Searching…" : "Search"}
      </button>
    </div>
    <p id="place-search-status" className="muted discovery-place-message" hidden={!status} role="status">{status}</p>
    {!!matches.length && <ul className="address-matches driver-place-matches" aria-label="Place suggestions in India">
      {matches.map((match) => <li key={`${match.label}-${match.latitude}-${match.longitude}`}>
        <button type="button" className="address-match driver-place-match" onClick={() => applySearch(match)}>
          <strong>{match.label}</strong>
          <small className="muted">{match.landmark ? "Search around this landmark" : match.approximate ? "Approximate area" : "Search this area"}</small>
        </button>
      </li>)}
    </ul>}
    {searched && !searching && <button className="quiet-button driver-name-search" type="button" onClick={() => applySearch(null, searched)}>
      Search station names for “{searched}”
    </button>}
  </div>;
}
