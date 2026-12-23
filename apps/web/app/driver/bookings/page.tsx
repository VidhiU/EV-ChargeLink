import Link from "next/link";
import { api, ApiError, requireWorkspace } from "@/lib/api";
import { istDate, istRange, query, rupees, titleCase } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";
import { BookingDateFilters, BookingStatusFilter, HistoryFilterActions, searchValue, type HistorySearch } from "@/app/booking-history-filters";
import { WorkspaceHeader } from "@/app/workspace-header";

const path = "/driver/bookings";

export default async function DriverBookingsPage({ searchParams }: { searchParams: Promise<HistorySearch> }) {
  const { account, token } = await requireWorkspace("driver");
  const search = await searchParams;
  const status = searchValue(search.status);
  const fromDate = searchValue(search.from_date);
  const toDate = searchValue(search.to_date);
  const filters = { status, from_date: fromDate, to_date: toDate, q: searchValue(search.q), sort: searchValue(search.sort) };
  const cursor = searchValue(search.cursor);
  let page: Schema["DriverBookingPage"] | undefined;
  let filterError: string | undefined;
  try {
    page = await api<Schema["DriverBookingPage"]>(`/api/v1/driver/bookings/history${query({ ...filters, cursor })}`, {}, token);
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
        <form action={path} className="surface roomy history-filters" aria-label="Filter bookings">
          <div className="history-filter-fields">
            <label className="field-label">Search bookings
              <input className="field" type="search" name="q" maxLength={120} defaultValue={filters.q}
                placeholder="Station, vehicle or booking reference" />
            </label>
            <BookingStatusFilter value={status} />
            <BookingDateFilters fromDate={fromDate} toDate={toDate} />
            <label className="field-label">Slot date order
              <select className="field" name="sort" defaultValue={filters.sort ?? "newest"}>
                <option value="newest">Newest first</option><option value="oldest">Oldest first</option>
              </select>
            </label>
          </div>
          <HistoryFilterActions resetHref="/driver/bookings" />
          {filterError && <p className="form-error" role="alert">{filterError}</p>}
        </form>
        <ul className="stack-list">
          {page?.bookings.map((booking) => <li className="surface row-card" key={booking.id}>
            <div><h2>{booking.station_name}</h2>
              <p className="muted">{istDate(booking.starts_at)} · {istRange(booking.starts_at, booking.ends_at)}</p>
              <p>{booking.charger_type} · {booking.connector_type} · {booking.vehicle}</p>
              <p>{rupees(booking.amount_paise)}{booking.complaint_status && ` · Complaint ${titleCase(booking.complaint_status).toLowerCase()}`}</p></div>
            <div className="inline-form"><span className={`badge ${booking.status === "confirmed" ? "green" : "subtle"}`}>{titleCase(booking.status)}</span>
              <Link className="outline-button" href={`/driver/bookings/${booking.id}`}>View booking</Link></div>
          </li>)}
        </ul>
        {page && !page.bookings.length && <p className="surface roomy muted">
          {cursor || query(filters) ? "No bookings match this view." : "You haven’t booked a charging slot yet."}
        </p>}
        {page && (cursor || page.next_cursor) && <nav className="inline-form" aria-label="Booking history pages">
          {cursor && <Link className="outline-button" href={path + query(filters)}>First page</Link>}
          {page.next_cursor && <Link className="outline-button" href={path + query({ ...filters, cursor: page.next_cursor })}>Next page</Link>}
        </nav>}
      </main>
    </>
  );
}
