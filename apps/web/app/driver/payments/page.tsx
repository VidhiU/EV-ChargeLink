import Link from "next/link";
import { api, ApiError, requireWorkspace } from "@/lib/api";
import { istDay, istTime, query, rupees } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";
import { BookingDateFilters, HistoryFilterActions, searchValue, type HistorySearch } from "@/app/booking-history-filters";
import { Empty, OperationsPage, Status } from "@/app/operations-ui";

const labels = {
  payment: { status: "paid", amount: "Amount paid", reference: "Test payment reference" },
  declined: { status: "declined", amount: "Attempted charge", reference: "Test attempt reference" },
  refund: { status: "refunded", amount: "Amount refunded", reference: "Original test payment reference" },
};

export default async function PaymentHistory({ searchParams }: { searchParams: Promise<HistorySearch> }) {
  const { account, token } = await requireWorkspace("driver");
  const search = await searchParams;
  const kind = searchValue(search.kind);
  const fromDate = searchValue(search.from_date);
  const toDate = searchValue(search.to_date);
  const cursor = searchValue(search.cursor);
  const filters = { kind, from_date: fromDate, to_date: toDate };
  const historyUrl = "/driver/payments";
  let page: Schema["PaymentActivityPage"] | undefined;
  let filterError: string | undefined;
  try {
    page = await api(`/api/v1/driver/payments/activity${query({ ...filters, cursor })}`, {}, token);
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 422) throw error;
    filterError = error.message;
  }

  return <OperationsPage account={account} active="/driver/payments" title="Payment history">
    <form action={historyUrl} className="surface roomy history-filters" aria-label="Filter payment history">
      <div className="history-filter-fields">
        <label className="field-label">Activity
          <select className="field" name="kind" defaultValue={kind ?? ""}>
            <option value="">All activity</option><option value="payment">Payments</option>
            <option value="refund">Refunds</option><option value="declined">Declined attempts</option>
          </select>
        </label>
        <BookingDateFilters fromDate={fromDate} toDate={toDate} />
      </div>
      <HistoryFilterActions resetHref={historyUrl} />
      {filterError && <p className="form-error" role="alert">{filterError}</p>}
    </form>
    {page && (page.entries.length ? <ul className="stack-list">{page.entries.map((entry) => {
      const label = labels[entry.kind];
      const refundPending = entry.kind === "refund" && entry.refund_status === "pending";
      const refundFailed = entry.kind === "refund" && entry.refund_status === "failed";
      return <li className="surface roomy" key={`${entry.kind}-${entry.id}`}>
        <div className="card-heading"><h2>{entry.station_name}</h2><Status status={refundPending ? "refund_pending" : refundFailed ? "refund_failed" : label.status} /></div>
        <p className="muted"><time dateTime={entry.occurred_at}>
          {istDay(new Date(entry.occurred_at))} · {istTime(entry.occurred_at)} IST
        </time></p>
        <p className="price-line"><span>{refundPending || refundFailed ? "Refund amount" : label.amount}</span><strong>{rupees(entry.amount_paise)}</strong></p>
        {(entry.gateway_reference || entry.payment_reference) && <div>
          <p className="muted">{entry.gateway_reference ? "Gateway reference" : label.reference}</p><p className="booking-code">{entry.gateway_reference || entry.payment_reference}</p>
        </div>}
        <Link className="outline-button" href={`/driver/bookings/${entry.booking_id}`}>View booking</Link>
      </li>;
    })}</ul> : <Empty>{kind || fromDate || toDate || cursor
      ? "No payment activity matches this view." : "Your payment attempts and refunds will appear here."}</Empty>)}
    {page && (cursor || page.older_cursor) && <nav className="inline-form" aria-label="Payment history pages">
      {cursor && <Link className="outline-button" href={`${historyUrl}${query(filters)}`}>Newest entries</Link>}
      {page.older_cursor && <Link className="outline-button" href={`${historyUrl}${query({ ...filters, cursor: page.older_cursor })}`}>
        Older entries
      </Link>}
    </nav>}
  </OperationsPage>;
}
