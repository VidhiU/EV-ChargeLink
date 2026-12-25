import Link from "next/link";
import { api, ApiError, requireWorkspace } from "@/lib/api";
import { istDate, istRange, query, rupees, titleCase } from "@/lib/booking-ui";
import type { Schema, Station } from "@/lib/contracts";
import { BookingDateFilters, BookingStatusFilter, HistoryFilterActions, searchValue, type HistorySearch } from "@/app/booking-history-filters";
import { WorkspaceHeader } from "@/app/workspace-header";
import { CancelBooking } from "./cancel-booking";

const path = "/operator/bookings";

export default async function OperatorBookings({ searchParams }: { searchParams: Promise<HistorySearch> }) {
  const { account, token } = await requireWorkspace("operator");
  const search = await searchParams;
  const stationId = searchValue(search.station_id);
  const chargerId = searchValue(search.charger_id);
  const status = searchValue(search.status);
  const fromDate = searchValue(search.from_date);
  const toDate = searchValue(search.to_date);
  const paymentStatus = searchValue(search.payment_status);
  const complaintStatus = searchValue(search.complaint_status);
  const sort = searchValue(search.sort);
  const filters = { station_id: stationId, charger_id: chargerId, status, from_date: fromDate, to_date: toDate,
    payment_status: paymentStatus, complaint_status: complaintStatus, sort: sort === "newest" ? undefined : sort };
  const pages = { ...filters, upcoming_cursor: searchValue(search.upcoming_cursor), past_cursor: searchValue(search.past_cursor) };
  const hasFilters = Boolean(query(filters));
  const [stations, result] = await Promise.all([
    api<Station[]>("/api/v1/operator/stations", {}, token),
    api<Schema["OperatorBookingHistory"]>(`/api/v1/operator/bookings/history${query(pages)}`, {}, token)
      .then((history) => ({ history, filterError: undefined }))
      .catch((error: unknown) => {
        if (!(error instanceof ApiError) || error.status !== 422) throw error;
        return { history: undefined, filterError: error.message };
      }),
  ]);
  const { history, filterError } = result;
  const upcoming = history?.upcoming.bookings ?? [];
  const past = history?.past.bookings ?? [];
  return (
    <>
      <WorkspaceHeader account={account} active="/operator/bookings" />
      <main className="flow-page standard-width">
        <div className="flow-heading"><h1>Bookings &amp; Session History</h1></div>
        <form action={path} className="surface roomy history-filters" aria-label="Filter sessions">
          <div className="history-filter-fields">
            <label className="field-label">Station
              <select className="field" name="station_id" defaultValue={stationId ?? ""}>
                <option value="">All stations</option>
                {stations.map((station) => <option value={station.id} key={station.id}>{station.name}</option>)}
              </select>
            </label>
            <label className="field-label">Charger
              <select className="field" name="charger_id" defaultValue={chargerId ?? ""}>
                <option value="">All chargers</option>
                {stations.filter((station) => station.chargers.length || station.retired_chargers?.length).map((station) =>
                  <optgroup label={station.name} key={station.id}>
                    {station.chargers.map((charger, index) => <option value={charger.id} key={charger.id}>
                      Charger {index + 1} · {charger.connector_type} · {Number(charger.power_kw)} kW
                    </option>)}
                    {station.retired_chargers?.map((charger) => <option value={charger.id} key={charger.id}>
                      Retired · {charger.connector_type} · {Number(charger.power_kw)} kW
                    </option>)}
                  </optgroup>)}
              </select>
            </label>
            <BookingDateFilters fromDate={fromDate} toDate={toDate} />
            <BookingStatusFilter value={status} confirmedOnly />
            <label className="field-label">Payment status
              <select className="field" name="payment_status" defaultValue={paymentStatus ?? ""}>
                <option value="">All payments</option><option value="test_paid">Test paid</option><option value="refunded">Refunded</option>
                <option value="refund_pending">Refund processing</option><option value="refund_failed">Refund requires review</option>
              </select>
            </label>
            <label className="field-label">Complaint status
              <select className="field" name="complaint_status" defaultValue={complaintStatus ?? ""}>
                <option value="">All complaints</option><option value="none">No complaint</option>
                {["raised", "under_review", "rejected", "resolved", "withdrawn"].map((state) =>
                  <option value={state} key={state}>{titleCase(state)}</option>)}
              </select>
            </label>
            <label className="field-label">Past sessions order
              <select className="field" name="sort" defaultValue={sort ?? "newest"}>
                <option value="newest">Newest first</option><option value="oldest">Oldest first</option>
              </select>
            </label>
          </div>
          <HistoryFilterActions resetHref={path} />
          {filterError && <p className="form-error" role="alert">{filterError}</p>}
        </form>
        {history && <><section id="upcoming-bookings">
          <h2>Current &amp; Upcoming Bookings</h2>
          {!upcoming.length && <p className="surface roomy muted">{hasFilters ? "No current or upcoming bookings match these filters." : "No upcoming confirmed bookings on this page."}</p>}
          <ul className="operator-booking-grid">
            {upcoming.map((booking) => <li key={booking.id} className="surface roomy operator-booking">
              <div className="card-heading"><h3>{booking.station_name}</h3><span className="badge green">Confirmed</span></div>
              <dl className="booking-facts">
                <div><dt>Time slot</dt><dd>{istDate(booking.starts_at)} · {istRange(booking.starts_at, booking.ends_at)}</dd></div>
                <div><dt>Charger</dt><dd>{booking.charger_type} · {booking.connector_type} · {booking.power_kw} kW</dd></div>
                <div><dt>Driver</dt><dd>{booking.driver_first_name} ({booking.driver_phone_masked})</dd></div>
                <div><dt>Vehicle</dt><dd>{booking.vehicle} · {booking.vehicle_registration}</dd></div>
              </dl>
              <p className="tinted-panel payment-strip">{titleCase(booking.payment_status)} <strong>{rupees(booking.amount_paise)} · {rupees(booking.operator_share_paise)} operator share</strong></p>
              {booking.complaint_status && <p className="muted">Complaint · {titleCase(booking.complaint_status)}</p>}
              <Link className="outline-button" href={`/operator/bookings/${booking.id}`}>View booking</Link>
              <CancelBooking bookingId={booking.id} />
            </li>)}
          </ul>
          <HistoryPages filterValues={pages} cursorKey="upcoming_cursor" next={history.upcoming.next_cursor} />
        </section>
        <section id="past-bookings" className="past-bookings"><h2>Past Bookings</h2>
          {past.length ? <div className="surface table-scroll"><table>
            <thead><tr><th>Station &amp; slot</th><th>Driver &amp; vehicle</th><th>Payment</th><th>Booking</th><th>Complaint</th><th>Details</th></tr></thead>
            <tbody>{past.map((booking) => <tr key={booking.id}>
              <td>{booking.station_name}<br />{istDate(booking.starts_at)} · {istRange(booking.starts_at, booking.ends_at)}<br />{booking.charger_type} · {booking.connector_type} · {booking.power_kw} kW</td>
              <td>{booking.driver_first_name} ({booking.driver_phone_masked})<br />{booking.vehicle}</td>
              <td>{rupees(booking.amount_paise)}<br />{titleCase(booking.payment_status)}</td>
              <td><span className="badge subtle">{titleCase(booking.status)}</span></td>
              <td>{booking.complaint_status ? titleCase(booking.complaint_status) : "—"}</td>
              <td><Link className="outline-button" href={`/operator/bookings/${booking.id}`}>View booking</Link></td>
            </tr>)}</tbody>
          </table></div> : <p className="surface roomy muted">{hasFilters ? "No past bookings match these filters." : "No past bookings on this page."}</p>}
          <HistoryPages filterValues={pages} cursorKey="past_cursor" next={history.past.next_cursor} />
        </section></>}
      </main>
    </>
  );
}

function HistoryPages({ filterValues, cursorKey, next }: {
  filterValues: Record<string, string | undefined>;
  cursorKey: "upcoming_cursor" | "past_cursor";
  next: string | null;
}) {
  const upcoming = cursorKey === "upcoming_cursor";
  const anchor = upcoming ? "#upcoming-bookings" : "#past-bookings";
  const current = filterValues[cursorKey];
  if (!current && !next) return null;
  return <nav className="inline-form" aria-label={upcoming ? "Upcoming booking pages" : "Past booking pages"}>
    {current && <Link className="outline-button" href={path + query({ ...filterValues, [cursorKey]: undefined }) + anchor}>First page</Link>}
    {next && <Link className="outline-button" href={path + query({ ...filterValues, [cursorKey]: next }) + anchor}>Next page</Link>}
  </nav>;
}
