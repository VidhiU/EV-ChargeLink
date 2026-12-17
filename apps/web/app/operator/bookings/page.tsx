import { api, requireWorkspace } from "@/lib/api";
import { istDate, istRange, rupees, titleCase } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";
import { WorkspaceHeader } from "@/app/workspace-header";
import { operatorTool } from "@/app/operations-actions";
import { WorkflowForm } from "@/app/workflow-form";

export default async function OperatorBookings() {
  const { account, token } = await requireWorkspace("operator");
  const bookings = await api<Schema["OperatorBookingView"][]>("/api/v1/operator/bookings", {}, token);
  const now = Date.now();
  const upcoming = bookings.filter((booking) => booking.status === "confirmed" && new Date(booking.ends_at).getTime() > now).reverse();
  const past = bookings.filter((booking) => booking.status !== "confirmed" || new Date(booking.ends_at).getTime() <= now);
  return (
    <>
      <WorkspaceHeader account={account} active="/operator/bookings" />
      <main className="flow-page standard-width">
        <div className="flow-heading"><div><h1>Bookings &amp; Session History</h1><p className="muted">Confirmed reservations across your stations.</p></div></div>
        <section>
          <h2>Current &amp; Upcoming Bookings ({upcoming.length})</h2>
          {!upcoming.length && <p className="surface roomy muted">No upcoming confirmed bookings.</p>}
          <ul className="operator-booking-grid">
            {upcoming.map((booking) => <li key={booking.id} className="surface roomy operator-booking">
              <div className="card-heading"><h3>{booking.station_name}</h3><span className="badge green">Confirmed</span></div>
              <dl className="booking-facts">
                <div><dt>Time slot</dt><dd>{istDate(booking.starts_at)} · {istRange(booking.starts_at, booking.ends_at)}</dd></div>
                <div><dt>Charger</dt><dd>{booking.charger_type} · {booking.connector_type} · {booking.power_kw} kW</dd></div>
                <div><dt>Driver</dt><dd>{booking.driver_first_name} ({booking.driver_phone_masked})</dd></div>
                <div><dt>Vehicle</dt><dd>{booking.vehicle} · {booking.vehicle_registration}</dd></div>
              </dl>
              <p className="tinted-panel payment-strip">Test payment <strong>{rupees(booking.amount_paise)} · {rupees(booking.operator_share_paise)} operator share</strong></p>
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
            <thead><tr><th>Station &amp; slot</th><th>Driver &amp; vehicle</th><th>Amount</th><th>Status</th></tr></thead>
            <tbody>{past.map((booking) => <tr key={booking.id}>
              <td>{booking.station_name}<br />{istDate(booking.starts_at)} · {istRange(booking.starts_at, booking.ends_at)}</td>
              <td>{booking.driver_first_name} ({booking.driver_phone_masked})<br />{booking.vehicle}</td>
              <td>{rupees(booking.amount_paise)}</td><td><span className="badge subtle">{titleCase(booking.status)}</span></td>
            </tr>)}</tbody>
          </table></div> : <p className="surface roomy muted">No past bookings.</p>}
        </section>
      </main>
    </>
  );
}
