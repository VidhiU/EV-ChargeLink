import Link from "next/link";
import { notFound } from "next/navigation";
import { api, ApiError, requireWorkspace } from "@/lib/api";
import { istDay, istRange, istTime, rupees, titleCase } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";
import { WorkspaceHeader } from "@/app/workspace-header";
import { CancelBooking } from "../cancel-booking";
import { ComplaintPhotos } from "@/app/complaint-photos";

function timestamp(value: string) {
  return `${istDay(new Date(value))} · ${istTime(value)} IST`;
}

export default async function OperatorBookingDetails({ params }: { params: Promise<{ bookingId: string }> }) {
  const { account, token } = await requireWorkspace("operator");
  const { bookingId } = await params;
  let booking: Schema["OperatorBookingDetail"];
  try {
    booking = await api(`/api/v1/operator/bookings/${encodeURIComponent(bookingId)}`, {}, token);
  } catch (error) {
    if (error instanceof ApiError && (error.status === 404 || error.status === 422)) notFound();
    throw error;
  }
  const canCancel = booking.status === "confirmed" && new Date(booking.ends_at).getTime() > Date.now();

  return <>
    <WorkspaceHeader account={account} active="/operator/bookings" />
    <main className="flow-page standard-width">
      <Link className="breadcrumb" href="/operator/bookings">← Bookings &amp; Session History</Link>
      <div className="flow-heading"><div>
        <h1>Booking details</h1><p className="booking-code">{booking.id}</p>
      </div><span className={`badge ${booking.status === "confirmed" ? "green" : "subtle"}`}>{titleCase(booking.status)}</span></div>
      <div className="booking-columns">
        <div className="stack-list">
          <section className="surface roomy">
            <h2>{booking.station_name}</h2><p className="muted">{booking.station_location}</p>
            <dl className="booking-facts">
              <div><dt>Time slot</dt><dd>{istDay(new Date(booking.starts_at))} · {istRange(booking.starts_at, booking.ends_at)}</dd></div>
              <div><dt>Charger</dt><dd>{booking.charger_type} · {booking.connector_type} · {booking.power_kw} kW</dd></div>
              <div><dt>Driver</dt><dd>{booking.driver_first_name} ({booking.driver_phone_masked})</dd></div>
              <div><dt>Vehicle</dt><dd>{booking.vehicle} · {booking.vehicle_registration}</dd></div>
              {booking.vehicle_battery_kwh != null && <div><dt>Vehicle battery</dt><dd>{booking.vehicle_battery_kwh} kWh</dd></div>}
              {(booking.vehicle_max_ac_kw != null || booking.vehicle_max_dc_kw != null) && <div><dt>Vehicle charging limits</dt><dd>
                {[booking.vehicle_max_ac_kw != null ? `AC ${booking.vehicle_max_ac_kw} kW` : null,
                  booking.vehicle_max_dc_kw != null ? `DC ${booking.vehicle_max_dc_kw} kW` : null].filter(Boolean).join(" · ")}</dd></div>}
            </dl>
            {booking.cancellation_reason && <p className="muted">Cancellation reason · {booking.cancellation_reason}</p>}
            {canCancel && <CancelBooking bookingId={booking.id} />}
          </section>
          {booking.complaint && <section className="surface roomy">
            <div className="card-heading"><h2>Complaint</h2><span className="badge subtle">{titleCase(booking.complaint.status)}</span></div>
            <p>{titleCase(booking.complaint.category)} · {timestamp(booking.complaint.created_at)}</p>
            <p>{booking.complaint.description}</p>
            <ComplaintPhotos complaintId={booking.complaint.id} photos={booking.complaint.photos} />
          </section>}
        </div>
        <div className="stack-list">
          <section className="surface roomy">
            <div className="card-heading"><h2>Payment</h2><span className="badge subtle">{titleCase(booking.payment_status)}</span></div>
            <p className="price-line"><span>Amount paid</span><strong>{rupees(booking.amount_paise)}</strong></p>
            <p className="price-line"><span>Commission at booking</span><strong>{rupees(booking.commission_paise)}</strong></p>
            <p className="price-line"><span>Operator share at booking</span><strong>{rupees(booking.operator_share_paise)}</strong></p>
            {booking.refund_paise != null && <div className="tinted-panel">
              <p className="price-line"><span>{booking.refund_status === "pending" ? "Refund processing" : booking.refund_status === "failed" ? "Refund requires review" : "Refund"}</span><strong>{rupees(booking.refund_paise)}</strong></p>
              {booking.refund_at && <p>{timestamp(booking.refund_at)}</p>}
              {booking.refund_reason && <p>{booking.refund_reason}</p>}
            </div>}
          </section>
          <section className="surface roomy">
            <h2>Booking timeline</h2>
            <dl className="booking-facts">
              <div><dt>Created</dt><dd>{timestamp(booking.created_at)}</dd></div>
              <div><dt>Paid</dt><dd>{timestamp(booking.paid_at)}</dd></div>
              <div><dt>Confirmed</dt><dd>{timestamp(booking.confirmed_at)}</dd></div>
              {booking.settled_at && <div><dt>Settled</dt><dd>{timestamp(booking.settled_at)}</dd></div>}
              {booking.cancelled_at && <div><dt>Cancelled</dt><dd>{timestamp(booking.cancelled_at)}</dd></div>}
            </dl>
          </section>
        </div>
      </div>
    </main>
  </>;
}
