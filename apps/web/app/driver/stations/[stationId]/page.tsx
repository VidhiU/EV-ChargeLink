import { randomUUID } from "node:crypto";
import Image from "next/image";
import Link from "next/link";
import { notFound } from "next/navigation";
import { api, ApiError, requireWorkspace } from "@/lib/api";
import { demoStationRevisionId, istDay, istRange, query, rupees } from "@/lib/booking-ui";
import type { Schema, Vehicle } from "@/lib/contracts";
import { WorkspaceHeader } from "@/app/workspace-header";
import { WorkflowForm } from "@/app/workflow-form";
import { holdBooking } from "@/app/booking-actions";
import { driverTool } from "@/app/operations-actions";
import { StationGallery } from "../../station-gallery";
import { DiscoveryVehicleSelect } from "../../discovery-vehicle-select";

const stationGallery = [230, 230, 236, 230];

export default async function DriverStationPage({ params, searchParams }: {
  params: Promise<{ stationId: string }>;
  searchParams: Promise<{ charger?: string; date?: string; vehicle?: string }>;
}) {
  const { account, token } = await requireWorkspace("driver");
  const { stationId } = await params;
  const fields = await searchParams;
  let station: Schema["PublicStation"];
  try {
    station = await api(`/api/v1/driver/stations/${stationId}`, {}, token);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) notFound();
    throw error;
  }
  const [vehicles, favorites, reviews, policy] = await Promise.all([
    api<Vehicle[]>("/api/v1/driver/vehicles", {}, token),
    api<{ id: string }[]>("/api/v1/driver/favorites", {}, token),
    api<Schema["StationReview"][]>(`/api/v1/driver/stations/${stationId}/reviews`, {}, token),
    api<{ advance_days: number; hold_minutes: number }>("/api/v1/driver/booking-policy", {}, token),
  ]);
  const vehicle = vehicles.find((item) => item.id === fields.vehicle) ?? vehicles[0];
  const charger = station.chargers.find((item) => item.id === fields.charger)
    ?? station.chargers.find((item) => item.connector_type === vehicle?.connector_type)
    ?? station.chargers[0];
  const today = istDay();
  const lastDay = istDay(new Date(Date.now() + policy.advance_days * 24 * 60 * 60 * 1000));
  const requestedDay = fields.date ?? today;
  const parsedDay = new Date(`${requestedDay}T00:00:00Z`);
  const validDay = /^\d{4}-\d{2}-\d{2}$/.test(requestedDay) && Number.isFinite(parsedDay.getTime())
    && parsedDay.toISOString().slice(0, 10) === requestedDay && requestedDay >= today && requestedDay <= lastDay;
  const date = validDay ? requestedDay : today;
  const slots = await api<Schema["SlotView"][]>(`/api/v1/driver/chargers/${charger.id}/slots${query({ day: date })}`, {}, token);
  const compatible = charger.connector_type === vehicle?.connector_type;
  const available = slots.some((slot) => slot.status === "available");
  const saved = favorites.some((row) => row.id === station.id);
  const rateLimit = charger.charger_type === "AC" ? vehicle?.max_ac_kw : vehicle?.max_dc_kw;
  const vehiclePower = rateLimit == null ? null : Number(rateLimit);
  const photoIds = station.photo_ids ?? [];
  const sampleGallery = !photoIds.length && station.published_revision_id === demoStationRevisionId && process.env.SHOW_DEMO_ACCOUNTS === "true";

  return (
    <>
      <WorkspaceHeader account={account} active="/driver" vehicle={vehicle} />
      <main className="flow-page station-page">
        <Link href={`/driver${query({ vehicle: vehicle?.id })}`} className="breadcrumb">← Find Stations</Link>
        <div className={`surface station-overview ${photoIds.length || sampleGallery ? "has-gallery" : ""}`}>
          {!!photoIds.length && <StationGallery ids={photoIds} stationName={station.name} stationType={station.station_type} />}
          {sampleGallery && <div className="station-gallery">
            <div className="gallery-main">
              <Image src="/design/station-main.jpg" width={512} height={279} alt="A car plugged into a covered charging bay" priority />
              <span className="badge green gallery-label">Authorized station</span>
            </div>
            <div className="gallery-thumbs">
              {stationGallery.map((height, i) => <Image key={i} src={`/design/station-gallery-${i + 1}.jpg`} width={423} height={height}
                alt={["Charging connector", "Parking and charging bays", "Station café", "Aerial view of the charging hub"][i]} />)}
            </div>
          </div>}
          <div className="station-copy">
            <p className="green-text small-label">● {station.chargers.length} verified {station.chargers.length === 1 ? "bay" : "bays"}</p>
            <h1>{station.name}</h1>
            <p className="muted">{station.location}{station.station_type === "private" && " · Exact location after confirmation"}</p>
            <p className="muted">{station.rating != null ? `★ ${station.rating.toFixed(1)} · ${station.review_count} reviews` : "No reviews yet"}</p>
            {station.station_type === "authorized" && <Link className="outline-button"
              href={`https://www.google.com/maps/dir/?api=1&destination=${station.latitude},${station.longitude}`}>Get directions</Link>}
            <WorkflowForm action={driverTool}><input type="hidden" name="id" value={station.id} />
              <input type="hidden" name="action" value={saved ? "unfavorite" : "favorite"} />
              <button className="outline-button" aria-pressed={saved}><span aria-hidden="true">{saved ? "♥" : "♡"}</span> {saved ? "Remove favorite" : "Save to favorites"}</button>
            </WorkflowForm>
            {station.facilities.length > 0 && <div className="tinted-panel amenities"><small>Available amenities</small>
              <div className="chips">{station.facilities.map((name) => <span className="badge" key={name}>{name}</span>)}</div>
            </div>}
          </div>
        </div>
        <div className="station-columns">
          <section className="surface roomy">
            <h2>Select Charger Bay</h2>
            <div className="bay-grid">
              {station.chargers.map((bay, i) => (
                <Link aria-current={bay.id === charger.id ? "true" : undefined} key={bay.id}
                  href={query({ charger: bay.id, date, vehicle: vehicle?.id })} className="bay-card">
                  <strong>Bay {String(i + 1).padStart(2, "0")}</strong>
                  <span className="badge subtle">{bay.connector_type}</span>
                  <small>{bay.charger_type} · {bay.power_kw} kW</small>
                  <small>{rupees(bay.price_per_hour_paise)} / hour</small>
                </Link>
              ))}
            </div>
            <form className="inline-form date-filter">
              <input type="hidden" name="charger" value={charger.id} />
              {vehicle && <input type="hidden" name="vehicle" value={vehicle.id} />}
              <label htmlFor="slot-date">Date (IST)</label>
              <input className="field" type="date" id="slot-date" name="date" min={today} max={lastDay} defaultValue={date} required />
              <button type="submit" className="outline-button">Show slots</button>
            </form>
            {!validDay && <p className="form-error" role="alert">Choose a date from {today} through {lastDay}. Showing today's slots.</p>}
            {!slots.length && <p className="muted">This charger has no operating hours on this date.</p>}
            {slots.length > 0 && !available && <p className="muted">No slots remain on this date. Choose another date.</p>}
            <ul className="slot-preview">
              {slots.map((slot) => <li key={slot.starts_at}>
                {istRange(slot.starts_at, slot.ends_at)}
                <span className={`badge ${slot.status === "available" ? "green" : "subtle"}`}>{slot.status}</span>
              </li>)}
            </ul>
          </section>
          <section className="surface roomy booking-summary">
            <h2>Booking Summary</h2>
            {vehicle && vehicles.length > 1 && <form aria-label="Choose charging vehicle">
              <input type="hidden" name="date" value={date} />
              <label className="field-label" htmlFor="discovery-vehicle">Charging vehicle
                <DiscoveryVehicleSelect vehicles={vehicles} selectedId={vehicle.id} />
              </label>
            </form>}
            {vehicle && <div className="tinted-panel"><small>Paired vehicle</small><strong>{vehicle.make} {vehicle.model}</strong>
              <p>{vehicle.registration_number} · {vehicle.connector_type}</p></div>}
            <p className="price-line"><span>One-hour reservation</span><strong>{rupees(charger.price_per_hour_paise)}</strong></p>
            {!compatible && <p className="form-error">Choose a bay that matches the selected vehicle.</p>}
            {compatible && vehiclePower != null && vehiclePower !== charger.power_kw && <p className="muted charging-power-note">
              {vehiclePower < charger.power_kw
                ? `This bay is rated at ${charger.power_kw} kW. Your vehicle accepts up to ${vehiclePower} kW for ${charger.charger_type} charging.`
                : `This bay delivers up to ${charger.power_kw} kW, below your vehicle's ${vehiclePower} kW ${charger.charger_type} charging limit.`}
            </p>}
            {compatible && vehicle && available && <WorkflowForm action={holdBooking}>
              <input type="hidden" name="charger_id" value={charger.id} />
              <input type="hidden" name="vehicle_id" value={vehicle.id} />
              <input type="hidden" name="request_id" value={randomUUID()} />
              <label className="field-label" htmlFor="slot">Available time</label>
              <select id="slot" className="field" name="starts_at" required>
                {slots.filter((slot) => slot.status === "available").map((slot) =>
                  <option key={slot.starts_at} value={slot.starts_at}>{istRange(slot.starts_at, slot.ends_at)}</option>
                )}
              </select>
              <p className="muted">Checkout holds the bay for up to {policy.hold_minutes} minutes.</p>
              <button className="green-button" type="submit">Continue to checkout</button>
            </WorkflowForm>}
          </section>
        </div>
        {reviews.length > 0 && <section className="surface roomy past-bookings"><h2>Recent reviews</h2>
          <ul className="activity-list">{reviews.map((review) => <li key={review.booking_id}>
            <strong>{review.rating} / 5</strong> · {review.reviewer}<p>{review.content}</p>
          </li>)}</ul>
        </section>}
      </main>
    </>
  );
}
