import Link from "next/link";
import { api, ApiError, requireWorkspace } from "@/lib/api";
import { istDate, istRange, query, rupees, titleCase } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";
import { BookingDateFilters, BookingStatusFilter, HistoryFilterActions, searchValue, type HistorySearch } from "@/app/booking-history-filters";
import { WorkspaceHeader } from "@/app/workspace-header";

export default async function DriverBookingsPage({ searchParams }: { searchParams: Promise<HistorySearch> }) {
  const { account, token } = await requireWorkspace("driver");
  const search = await searchParams;
  const status = searchValue(search.status);
  const fromDate = searchValue(search.from_date);
  const toDate = searchValue(search.to_date);
  const filters = query({ status, from_date: fromDate, to_date: toDate });
  let bookings: Schema["BookingView"][] = [];
  let filterError: string | undefined;
  try {
    bookings = await api<Schema["BookingView"][]>(`/api/v1/driver/bookings${filters}`, {}, token);
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 422) throw error;
    filterError = error.message;
  }
  return (
    <>
      <WorkspaceHeader account={account} active="/driver/bookings" />
      <main className="flow-page standard-width">
        <div className="flow-heading"><div><h1>My Bookings</h1><p className="muted">Charging reservations and checkout history.</p></div>
          <Link href="/driver" className="green-button">Find Stations</Link></div>
        <form className="surface roomy history-filters" aria-label="Filter bookings">
          <div className="history-filter-fields">
            <BookingStatusFilter value={status} />
            <BookingDateFilters fromDate={fromDate} toDate={toDate} />
          </div>
          <HistoryFilterActions resetHref="/driver/bookings" />
          {filterError && <p className="form-error" role="alert">{filterError}</p>}
        </form>
        <ul className="stack-list">
          {bookings.map((booking) => <li className="surface row-card" key={booking.id}>
            <div><h2>{booking.station_name}</h2>
              <p className="muted">{istDate(booking.starts_at)} · {istRange(booking.starts_at, booking.ends_at)}</p>
              <p>{booking.charger_type} · {booking.connector_type} · {booking.vehicle}</p>
              <p>{rupees(booking.amount_paise)}{booking.complaint_status && ` · Complaint ${titleCase(booking.complaint_status).toLowerCase()}`}</p></div>
            <div className="inline-form"><span className={`badge ${booking.status === "confirmed" ? "green" : "subtle"}`}>{titleCase(booking.status)}</span>
              <Link className="outline-button" href={`/driver/bookings/${booking.id}`}>View booking</Link></div>
          </li>)}
        </ul>
        {!bookings.length && !filterError && <p className="surface roomy muted">
          {filters ? "No bookings match these filters." : "You haven’t booked a charging slot yet."}
        </p>}
      </main>
    </>
  );
}
