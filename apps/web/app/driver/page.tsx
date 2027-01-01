import Image from "next/image";
import Link from "next/link";
import { redirect } from "next/navigation";
import { api, ApiError, requireWorkspace } from "@/lib/api";
import { amenities, demoStationRevisionId, query, rupees } from "@/lib/booking-ui";
import type { Schema, Vehicle } from "@/lib/contracts";
import { readDriverLocation } from "@/lib/driver-location";
import { readPlaceSelection } from "@/lib/driver-place";
import { defaultMapTileUrl } from "@/lib/map-style";
import { WorkspaceHeader } from "../workspace-header";
import { StationMap } from "./station-map";
import { DiscoveryVehicleSelect } from "./discovery-vehicle-select";
import { DriverPlaceSearch } from "./place-search";

export default async function DriverDiscovery({ searchParams }: {
  searchParams: Promise<{ place?: string; area?: string; vehicle?: string; compatible?: string; charger_type?: string;
    station_type?: string; minimum_kw?: string; maximum_kw?: string; minimum_rating?: string; facility?: string; available_today?: string;
    radius_km?: string }>;
}) {
  const { account, token } = await requireWorkspace("driver");
  const filters = await searchParams;
  const vehicles = await api<Vehicle[]>("/api/v1/driver/vehicles", {}, token);
  if (vehicles.length === 0) redirect("/driver/profile");
  const selected = vehicles.find((vehicle) => vehicle.id === filters.vehicle) ?? vehicles[0];
  const location = await readDriverLocation(account.id);
  const requestedRadius = filters.radius_km ?? "25";
  const radius = ["5", "10", "25", "50", "100", "all"].includes(requestedRadius) ? requestedRadius : "25";
  const placeQuery = typeof filters.place === "string" ? filters.place.trim().slice(0, 120) : "";
  const searchArea = readPlaceSelection(filters.area);
  const nearby = searchArea || placeQuery || radius === "all" ? null : location;
  const center = searchArea ?? nearby;
  const bounds = searchArea?.bounds;
  const [catalog, favorites] = await Promise.all([api<Schema["PublicStation"][]>(`/api/v1/driver/stations${query({
    place: searchArea ? undefined : placeQuery, vehicle_id: selected.id, compatible: filters.compatible === "false" ? "false" : undefined,
    charger_type: filters.charger_type === "AC" || filters.charger_type === "DC" ? filters.charger_type : undefined,
    station_type: filters.station_type, minimum_kw: filters.minimum_kw, maximum_kw: filters.maximum_kw,
    minimum_rating: filters.minimum_rating, facility: filters.facility, available_today: filters.available_today,
    latitude: center?.latitude.toString(), longitude: center?.longitude.toString(), radius_km: nearby ? radius : undefined,
    south: bounds?.south.toString(), north: bounds?.north.toString(), west: bounds?.west.toString(), east: bounds?.east.toString(),
  })}`, {}, token).then((stations) => ({ stations, error: undefined })).catch((error: unknown) => {
    if (!(error instanceof ApiError) || error.status !== 422) throw error;
    return { stations: [], error: error.message };
  }), api<{ id: string }[]>("/api/v1/driver/favorites", {}, token)]);
  const { stations } = catalog;
  const favoriteIds = new Set(favorites.map((favorite) => favorite.id));
  const stationHref = (id: string) => `/driver/stations/${id}${query({ vehicle: selected.id })}`;
  const pins = stations.map((station) => ({
    ...station, href: stationHref(station.id),
    favorite: favoriteIds.has(station.id),
    label: `${rupees(Math.min(...station.chargers.map((charger) => charger.price_per_hour_paise)))}/h`,
  }));

  return (
    <div className="driver-discovery-page">
      <WorkspaceHeader account={account} active="/driver" vehicle={selected} />
      <main className="discovery-layout">
        <section className="discovery-sidebar" aria-labelledby="discovery-title">
          <h1 className="sr-only" id="discovery-title">Find charging stations</h1>
          <form className="filter-form" aria-label="Filter charging stations">
            <DriverPlaceSearch key={searchArea ? JSON.stringify(searchArea) : placeQuery} area={searchArea} stationQuery={placeQuery} />
            <details className="discovery-filters-more" open={Boolean(filters.station_type || filters.minimum_kw ||
              filters.maximum_kw || filters.minimum_rating || filters.facility || filters.available_today) || undefined}>
              <summary>More filters</summary>
              <div className="form-grid">
                <label className="field-label">Station type<select className="field" name="station_type" defaultValue={filters.station_type ?? ""}>
                  <option value="">All types</option><option value="authorized">Authorized</option><option value="private">Private host</option>
                </select></label>
                <label className="field-label">Facility<select className="field" name="facility" defaultValue={filters.facility ?? ""}>
                  <option value="">Any facility</option>{amenities.map((item) => <option key={item}>{item}</option>)}
                </select></label>
                <label className="field-label">Min kW<input className="field" name="minimum_kw" type="number" min="0" step=".01" defaultValue={filters.minimum_kw} /></label>
                <label className="field-label">Max kW<input className="field" name="maximum_kw" type="number" min=".01" step=".01" defaultValue={filters.maximum_kw} /></label>
                <label className="field-label">Rating<select className="field" name="minimum_rating" defaultValue={filters.minimum_rating ?? ""}>
                  <option value="">Any rating</option><option value="3">3 and up</option><option value="4">4 and up</option><option value="5">5</option>
                </select></label>
                <label className="checkbox-label"><input type="checkbox" name="available_today" value="true" defaultChecked={filters.available_today === "true"} /> Available today</label>
              </div>
              <button className="outline-button" type="submit">Apply filters</button>
            </details>
            <div className="discovery-filters">
              <label className="sr-only" htmlFor="discovery-vehicle">Vehicle</label>
              <DiscoveryVehicleSelect vehicles={vehicles} selectedId={selected.id} />
              <label className="sr-only" htmlFor="compatible">Compatibility</label>
              <select className="field green-filter" id="compatible" name="compatible" defaultValue={filters.compatible === "false" ? "false" : "true"}>
                <option value="true">{selected.connector_type} matched</option><option value="false">All connectors</option>
              </select>
              <label className="sr-only" htmlFor="charger-type">Charger type</label>
              <select className="field" id="charger-type" name="charger_type" defaultValue={filters.charger_type ?? ""}>
                <option value="">AC and DC</option><option value="DC">DC fast</option><option value="AC">AC</option>
              </select>
              {location && !placeQuery && !searchArea && <label className="field-label discovery-radius">Search radius
                <select className="field" name="radius_km" key={radius} defaultValue={radius}>
                  {[5, 10, 25, 50, 100].map((km) => <option key={km} value={km}>Within {km} km</option>)}
                  <option value="all">All stations</option>
                </select>
              </label>}
            </div>
          </form>
          {(searchArea || placeQuery) && <div className="discovery-place-result">
            <strong>{searchArea?.label ?? `Station names matching “${placeQuery}”`}</strong>
            {searchArea?.approximate && <small className="muted">Approximate search area</small>}
            <Link href={`/driver${query({ ...filters, place: undefined, area: undefined })}`}>Clear search</Link>
          </div>}
          {catalog.error ? <p className="form-error" role="alert">{catalog.error}</p>
            : <p className="discovery-count"><span aria-hidden="true" className="status-dot" /> {stations.length} charging {stations.length === 1 ? "station" : "stations"}{nearby && ` within ${radius} km`}</p>}
          <ul className="discovery-results">
            {stations.map((station) => (
              <li className="surface discovery-card" key={station.id}>
                <span className="badge green">{station.station_type === "private" ? "Private host" : "Authorized station"}</span>
                <h2><Link href={stationHref(station.id)}>{station.name}</Link></h2>
                <p className="muted">{station.location}</p>
                {station.distance_km != null && <p className="muted">About {station.distance_km.toFixed(1)} km {searchArea ? "from the area center" : "away"}</p>}
                {station.rating != null && <p className="muted">★ {station.rating.toFixed(1)} ({station.review_count})</p>}
                {station.photo_ids?.length ? <Image unoptimized className="listing-photo" src={`/api/station-photos/${station.photo_ids[0]}`}
                  width={512} height={279} alt={`${station.name} charging station`} /> :
                  station.published_revision_id === demoStationRevisionId && process.env.SHOW_DEMO_ACCOUNTS === "true" && <Image className="listing-photo" src="/design/discovery-station.jpg" width={512} height={279} alt="Covered EV chargers at the sample station" />}
                <div className="discovery-spec">
                  <div><small>Compatible bays shown</small><strong>{station.chargers.length}</strong></div>
                  <div><small>Hourly rate from</small><strong>{rupees(Math.min(...station.chargers.map((charger) => charger.price_per_hour_paise)))}</strong></div>
                </div>
                <Link className="green-button" href={stationHref(station.id)}>View station &amp; slots</Link>
              </li>
            ))}
          </ul>
          {!catalog.error && !stations.length && <p className="muted empty-message">{searchArea ? `No charging stations found in ${searchArea.label} matching your filters.`
            : "No charging stations match these filters."}{nearby && " Try a larger radius or choose All stations."}</p>}
        </section>
        <StationMap pins={pins} locate position={nearby} searchArea={searchArea} tileUrl={process.env.MAP_TILE_URL || defaultMapTileUrl} />
      </main>
    </div>
  );
}
