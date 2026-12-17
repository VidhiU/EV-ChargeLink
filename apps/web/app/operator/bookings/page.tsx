import { api, ApiError, requireWorkspace } from "@/lib/api";
import { istDate, istRange, query, rupees, titleCase } from "@/lib/booking-ui";
import type { Schema, Station } from "@/lib/contracts";
import { BookingDateFilters, BookingStatusFilter, HistoryFilterActions, searchValue, type HistorySearch } from "@/app/booking-history-filters";
import { WorkspaceHeader } from "@/app/workspace-header";
import { operatorTool } from "@/app/operations-actions";
import { WorkflowForm } from "@/app/workflow-form";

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
  const filters = query({ station_id: stationId, charger_id: chargerId, status, from_date: fromDate, to_date: toDate,
    payment_status: paymentStatus, complaint_status: complaintStatus, sort: sort === "newest" ? undefined : sort });
  const [stations, result] = await Promise.all([
    api<Station[]>("/api/v1/operator/stations", {}, token),
    api<Schema["OperatorBookingView"][]>(`/api/v1/operator/bookings${filters}`, {}, token)
      .then((bookings) => ({ bookings, filterError: undefined }))
      .catch((error: unknown) => {
        if (!(error instanceof ApiError) || error.status !== 422) throw error;
        return { bookings: [], filterError: error.message };
      }),
  ]);
  const { bookings, filterError } = result;
  const now = Date.now();
  const upcoming = bookings.filter((booking) => booking.status === "confirmed" && new Date(booking.ends_at).getTime() > now);
  if (sort !== "oldest") upcoming.reverse();
  const past = bookings.filter((booking) => booking.status !== "confirmed" || new Date(booking.ends_at).getTime() <= now);
  return (
    <>
      <WorkspaceHeader account={account} active="/operator/bookings" />
      <main className="flow-page standard-width">
        <div className="flow-heading"><h1>Bookings &amp; Session History</h1></div>
        <form className="surface roomy history-filters" aria-label="Filter sessions">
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
                {stations.filter((station) => station.chargers.length).map((station) =>
                  <optgroup label={station.name} key={station.id}>
                    {station.chargers.map((charger, index) => <option value={charger.id} key={charger.id}>
                      Charger {index + 1} · {charger.connector_type} · {Number(charger.power_kw)} kW
                    </option>)}
                  </optgroup>)}
              </select>
            </label>
            <BookingDateFilters fromDate={fromDate} toDate={toDate} />
            <BookingStatusFilter value={status} confirmedOnly />
            <label className="field-label">Payment status
              <select className="field" name="payment_status" defaultValue={paymentStatus ?? ""}>
                <option value="">All payments</option><option value="test_paid">Test paid</option><option value="refunded">Refunded</option>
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
          <HistoryFilterActions resetHref="/operator/bookings" />
          {filterError && <p className="form-error" role="alert">{filterError}</p>}
        </form>
        {!filterError && <><section>
          <h2>Current &amp; Upcoming Bookings ({upcoming.length})</h2>
          {!upcoming.length && <p className="surface roomy muted">{filters ? "No current or upcoming bookings match these filters." : "No upcoming confirmed bookings."}</p>}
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
              <details className="edit-panel"><summary>Cancel booking</summary>
                <WorkflowForm action={operatorTool}>
                  <input type="hidden" name="id" value={booking.id} /><input type="hidden" name="action" value="cancel-booking" />
                  <label className="field-label">Category<select className="field" name="category">
                    <option value="charger_fault">Charger fault</option><option value="operator_unavailable">Operator unavailable</option>
                    <option value="other">Other</option>
                  </select></label>
                  <label className="field-label">Reason<input className="field" name="reason" maxLength={600} required /></label>
                  <button className="outline-button danger-button">Cancel and issue test refund</button>
                </WorkflowForm>
              </details>
            </li>)}
          </ul>
        </section>
        <section className="past-bookings"><h2>Past Bookings</h2>
          {past.length ? <div className="surface table-scroll"><table>
            <thead><tr><th>Station &amp; slot</th><th>Driver &amp; vehicle</th><th>Payment</th><th>Booking</th><th>Complaint</th></tr></thead>
            <tbody>{past.map((booking) => <tr key={booking.id}>
              <td>{booking.station_name}<br />{istDate(booking.starts_at)} · {istRange(booking.starts_at, booking.ends_at)}<br />{booking.charger_type} · {booking.connector_type} · {booking.power_kw} kW</td>
              <td>{booking.driver_first_name} ({booking.driver_phone_masked})<br />{booking.vehicle}</td>
              <td>{rupees(booking.amount_paise)}<br />{titleCase(booking.payment_status)}</td>
              <td><span className="badge subtle">{titleCase(booking.status)}</span></td>
              <td>{booking.complaint_status ? titleCase(booking.complaint_status) : "—"}</td>
            </tr>)}</tbody>
          </table></div> : <p className="surface roomy muted">{filters ? "No past bookings match these filters." : "No past bookings."}</p>}
        </section></>}
      </main>
    </>
  );
}
