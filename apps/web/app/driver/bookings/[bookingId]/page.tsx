import { randomUUID } from "node:crypto";
import Link from "next/link";
import { notFound } from "next/navigation";
import { api, ApiError, requireWorkspace } from "@/lib/api";
import { istDate, istRange, istTime, rupees, titleCase } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";
import { WorkspaceHeader } from "@/app/workspace-header";
import { WorkflowForm } from "@/app/workflow-form";
import { testPayment } from "@/app/booking-actions";
import { driverTool } from "@/app/operations-actions";
import { StationMap } from "../../station-map";

export default async function BookingDetails({ params }: { params: Promise<{ bookingId: string }> }) {
  const { account, token } = await requireWorkspace("driver");
  const { bookingId } = await params;
  let booking: Schema["BookingView"];
  try {
    booking = await api(`/api/v1/driver/bookings/${bookingId}`, {}, token);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) notFound();
    throw error;
  }
  const isConfirmed = booking.status === "confirmed";
  const isHeld = booking.status === "pending_payment";
  const review = booking.status === "completed"
    ? await api<{ rating: number; content: string | null; removed_at: string | null } | null>(
      `/api/v1/driver/bookings/${bookingId}/review`, {}, token
    )
    : null;
  const location = booking.latitude != null && booking.longitude != null
    ? { latitude: booking.latitude, longitude: booking.longitude } : null;

  return (
    <>
      <WorkspaceHeader account={account} active="/driver/bookings" />
      <main className="flow-page booking-page">
        <Link className="breadcrumb" href="/driver/bookings">← My Bookings</Link>
        <section className="surface roomy booking-banner">
          <div>
            <span className={`badge ${isConfirmed ? "green" : isHeld ? "amber" : "subtle"}`}>
              {isConfirmed ? "Confirmed & bay reserved" : titleCase(booking.status)}
            </span>
            <h1>{isConfirmed ? "Active Booking & Station Navigation" : isHeld ? "Complete your booking" : "Booking details"}</h1>
            <p className="muted">{istDate(booking.starts_at)} · {istRange(booking.starts_at, booking.ends_at)}</p>
            {booking.cancellation_reason && <p className="muted">{booking.cancellation_reason}</p>}
          </div>
          {isHeld && <div className="tinted-panel"><small>Hold expires</small><strong>{istTime(booking.hold_expires_at)} IST</strong></div>}
        </section>
        <div className="booking-columns">
          <div className="stack-list">
            <section className="surface roomy">
              <h2>{booking.station_name}</h2><p className="muted">{booking.station_location}</p>
              <div className="tinted-panel paired-panel">
                <div><strong>{booking.vehicle}</strong><p className="muted">{booking.vehicle_registration}</p></div>
                <span className="badge green">{booking.connector_type} · {booking.charger_type} {booking.power_kw} kW</span>
              </div>
            </section>
            {isConfirmed && location && <section className="surface roomy confirmed-map">
              <div className="flow-heading"><h2>Station directions</h2><Link className="outline-button"
                href={`https://www.google.com/maps/dir/?api=1&destination=${location.latitude},${location.longitude}`}>Get directions</Link></div>
              <StationMap pins={[{ ...location, id: booking.id, name: booking.station_name }]}
                tileUrl={process.env.MAP_TILE_URL || "https://tile.openstreetmap.org/{z}/{x}/{y}.png"} />
            </section>}
            {booking.can_report_issue && <Link className="outline-button" href={`/driver/complaints?booking=${booking.id}`}>Report an issue</Link>}
            {booking.status === "completed" && !review?.removed_at && <section className="surface roomy">
              <h2>{review ? "Your review" : "Review this station"}</h2>
              {review && <p>{review.rating} / 5 · {review.content}</p>}
              <WorkflowForm action={driverTool}><input type="hidden" name="id" value={booking.id} />
                <input type="hidden" name="action" value={review ? "remove-review" : "review"} />
                {!review && <><label className="field-label">Rating<select className="field" name="rating" defaultValue="5">
                  {[5,4,3,2,1].map((rating) => <option key={rating}>{rating}</option>)}
                </select></label><label className="field-label">Review<textarea className="field" name="content" maxLength={600} /></label></>}
                <button className={review ? "outline-button" : "green-button"}>{review ? "Remove review" : "Submit review"}</button>
              </WorkflowForm>
            </section>}
          </div>
          <section className="surface booking-pass">
            <h2>{isHeld ? "Test checkout" : "Booking reference"}</h2>
            <div className="roomy">
              <p className="booking-code">{booking.id}</p>
              <p className="price-line"><span>Total</span><strong>{rupees(booking.amount_paise)}</strong></p>
              {isHeld ? <WorkflowForm action={testPayment}>
                <input type="hidden" name="booking_id" value={booking.id} />
                <input type="hidden" name="request_id" value={randomUUID()} />
                <p className="muted">This checkout simulates a charge.</p>
                <button className="green-button" name="result" value="success" type="submit">Confirm test payment</button>
                <button className="outline-button" name="result" value="decline" type="submit">Simulate decline</button>
              </WorkflowForm> : <p className="muted">{booking.refund_paise ? `${rupees(booking.refund_paise)} refunded.` :
                booking.payment_status === "test_paid" ? "Test payment confirmed." : "Payment was not completed."}</p>}
            </div>
          </section>
        </div>
      </main>
    </>
  );
}
