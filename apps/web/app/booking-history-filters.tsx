import Link from "next/link";
import { titleCase } from "@/lib/booking-ui";

export type HistorySearch = Record<string, string | string[] | undefined>;

export function searchValue(value: string | string[] | undefined) {
  return Array.isArray(value) ? value.at(-1) : value;
}

export function BookingStatusFilter({ value, confirmedOnly = false }: { value?: string; confirmedOnly?: boolean }) {
  const statuses = confirmedOnly ? ["confirmed", "completed", "cancelled"] : ["pending_payment", "expired", "confirmed", "completed", "cancelled"];
  return <label className="field-label">Booking status
    <select className="field" name="status" defaultValue={value ?? ""}>
      <option value="">All statuses</option>
      {statuses.map((status) => <option value={status} key={status}>{titleCase(status)}</option>)}
    </select>
  </label>;
}

export function BookingDateFilters({ fromDate, toDate }: { fromDate?: string; toDate?: string }) {
  return <>
    <label className="field-label">From date (IST)
      <input className="field" type="date" name="from_date" defaultValue={fromDate} />
    </label>
    <label className="field-label">Through date (IST)
      <input className="field" type="date" name="to_date" defaultValue={toDate} />
    </label>
  </>;
}

export function HistoryFilterActions({ resetHref }: { resetHref: string }) {
  return <div className="inline-form">
    <button className="green-button" type="submit">Apply filters</button>
    <Link href={resetHref} className="outline-button">Clear filters</Link>
  </div>;
}
