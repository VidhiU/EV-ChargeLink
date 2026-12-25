import { randomUUID } from "node:crypto";
import Link from "next/link";
import { notFound } from "next/navigation";
import { api, ApiError, requireWorkspace } from "@/lib/api";
import { istDate, istDay, istRange, istTime, query, rupees, titleCase } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";
import { ComplaintCard, type Complaint } from "@/app/operations-ui";
import { WorkspaceHeader } from "@/app/workspace-header";
import { WorkflowForm } from "@/app/workflow-form";
import { testPayment } from "@/app/booking-actions";
import { driverTool } from "@/app/operations-actions";
import { ReportIssueForm } from "../../report-issue-form";
import { StationMap } from "../../station-map";
import { RazorpayCheckout, RefreshPaymentStatus } from "../../gateway-checkout";

export default async function BookingDetails({ params }: { params: Promise<{ bookingId: string }> }) {
  const { account, token } = await requireWorkspace("driver");
  const { bookingId } = await params;
  let booking: Schema["DriverBookingDetail"];
  try {
    booking = await api(`/api/v1/driver/bookings/${encodeURIComponent(bookingId)}`, {}, token);
  } catch (error) {
    if (error instanceof ApiError && (error.status === 404 || error.status === 422)) notFound();
    throw error;
  }
  const isConfirmed = booking.status === "confirmed";
  const isHeld = booking.status === "pending_payment";
  const [review, issues, checkout] = await Promise.all([
    booking.status === "completed"
      ? api<{ rating: number; content: string | null; removed_at: string | null } | null>(
        `/api/v1/driver/bookings/${booking.id}/review`, {}, token)
      : null,
    booking.complaint_status
      ? api<Complaint[]>(`/api/v1/complaints${query({ booking_id: booking.id })}`, {}, token)
      : [],
    isHeld ? api<Schema["CheckoutView"]>(`/api/v1/driver/bookings/${booking.id}/checkout`, {}, token)
      .catch((error: unknown) => { if (error instanceof ApiError && error.status === 503) return null; throw error; }) : null,
  ]);
  const complaint = issues[0];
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
                <div><strong>{booking.vehicle}</strong><p className="muted">{booking.vehicle_registration}
                  {booking.vehicle_battery_kwh != null && ` · ${booking.vehicle_battery_kwh} kWh`}</p>
                  {(booking.vehicle_max_ac_kw != null || booking.vehicle_max_dc_kw != null) && <p className="muted">
                    {[booking.vehicle_max_ac_kw != null ? `AC ${booking.vehicle_max_ac_kw} kW` : null,
                      booking.vehicle_max_dc_kw != null ? `DC ${booking.vehicle_max_dc_kw} kW` : null].filter(Boolean).join(" · ")}</p>}
                </div>
                <span className="badge green">{booking.connector_type} · {booking.charger_type} {booking.power_kw} kW</span>
              </div>
            </section>
            {isConfirmed && location && <section className="surface roomy confirmed-map">
              <div className="flow-heading"><h2>Station directions</h2><Link className="outline-button"
                href={`https://www.google.com/maps/dir/?api=1&destination=${location.latitude},${location.longitude}`}>Get directions</Link></div>
              <StationMap pins={[{ ...location, id: booking.id, name: booking.station_name }]}
                tileUrl={process.env.MAP_TILE_URL || "https://tile.openstreetmap.org/{z}/{x}/{y}.png"} />
            </section>}
            {complaint && <ComplaintCard item={complaint} role="driver" onBookingPage />}
            {booking.can_report_issue && !complaint && <details className="surface roomy edit-panel">
              <summary>Report an issue</summary>
              <ReportIssueForm bookingId={booking.id} />
            </details>}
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
              <p className="price-line"><span>{booking.paid_at ? "Amount paid" : "Reservation total"}</span><strong>{rupees(booking.amount_paise)}</strong></p>
              {isHeld ? checkout?.awaiting_capture ? <div className="stack-list">
                <p className="tinted-panel" role="status">Payment authorized. Waiting for gateway capture before confirming your booking.</p>
                <RefreshPaymentStatus />
              </div> : checkout?.provider === "razorpay_test" ? <RazorpayCheckout bookingId={booking.id} amount={booking.amount_paise} />
                : checkout?.provider === "local_test" ? <WorkflowForm action={testPayment}>
                  <input type="hidden" name="booking_id" value={booking.id} />
                  <input type="hidden" name="request_id" value={randomUUID()} />
                  <p className="muted">Local signed test gateway · No real money is used.</p>
                  <button className="green-button" name="result" value="success" type="submit">Confirm test payment</button>
                  <button className="outline-button" name="result" value="decline" type="submit">Simulate decline</button>
                  <button className="outline-button" name="result" value="delay" type="submit">Simulate delayed capture</button>
                </WorkflowForm> : <p className="form-error">The test gateway is currently unavailable.</p> : <>
                {booking.paid_at ? <p className="muted">Test payment captured · <time dateTime={booking.paid_at}>
                  {istDay(new Date(booking.paid_at))} · {istTime(booking.paid_at)} IST
                </time></p> : <p className="muted">Payment was not completed.</p>}
                {(booking.gateway_payment_reference || booking.payment_reference) && <div>
                  <p>{booking.payment_provider === "razorpay_test" ? "Razorpay test payment" : "Test payment reference"}</p>
                  <p className="booking-code">{booking.gateway_payment_reference || booking.payment_reference}</p>
                </div>}
                {booking.refund_paise != null && <section className="tinted-panel">
                  <p className="price-line"><span>{booking.refund_status === "pending" ? "Refund processing" : booking.refund_status === "failed" ? "Refund requires review" : "Refund issued"}</span><strong>{rupees(booking.refund_paise)}</strong></p>
                  {booking.refunded_at && <p><time dateTime={booking.refunded_at}>
                    {istDay(new Date(booking.refunded_at))} · {istTime(booking.refunded_at)} IST
                  </time></p>}
                  {booking.refund_reason && <p>{booking.refund_reason}</p>}
                  {booking.gateway_refund_reference && <p className="booking-code">{booking.gateway_refund_reference}</p>}
                  {booking.refund_status === "pending" && <RefreshPaymentStatus />}
                </section>}
              </>}
              {booking.extra_refunds?.map((refund) => <section className="tinted-panel" key={refund.payment_reference}>
                <p className="price-line"><span>Extra payment refund · {titleCase(refund.status)}</span><strong>{rupees(refund.amount_paise)}</strong></p>
                <p>{refund.reason}</p><p className="booking-code">{refund.refund_reference ?? refund.payment_reference}</p>
                {["queued", "processing"].includes(refund.status) && <RefreshPaymentStatus />}
              </section>)}
            </div>
          </section>
        </div>
      </main>
    </>
  );
}
