import Link from "next/link";
import { api, requireWorkspace } from "@/lib/api";
import { istDate, istRange, rupees, titleCase } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";
import { WorkspaceHeader } from "@/app/workspace-header";

export default async function DriverBookingsPage() {
  const { account, token } = await requireWorkspace("driver");
  const bookings = await api<Schema["BookingView"][]>("/api/v1/driver/bookings", {}, token);
  return (
    <>
      <WorkspaceHeader account={account} active="/driver/bookings" />
      <main className="flow-page standard-width">
        <div className="flow-heading"><div><h1>My Bookings</h1><p className="muted">Charging reservations and checkout history.</p></div>
          <Link href="/driver" className="green-button">Find Stations</Link></div>
        <ul className="stack-list">
          {bookings.map((booking) => <li className="surface row-card" key={booking.id}>
            <div><h2>{booking.station_name}</h2>
              <p className="muted">{istDate(booking.starts_at)} · {istRange(booking.starts_at, booking.ends_at)}</p>
              <p>{booking.connector_type} · {rupees(booking.amount_paise)}</p></div>
            <div className="inline-form"><span className={`badge ${booking.status === "confirmed" ? "green" : "subtle"}`}>{titleCase(booking.status)}</span>
              <Link className="outline-button" href={`/driver/bookings/${booking.id}`}>View booking</Link></div>
          </li>)}
        </ul>
        {!bookings.length && <p className="surface roomy muted">You haven’t booked a charging slot yet.</p>}
      </main>
    </>
  );
}
