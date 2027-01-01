import { displayCopy } from "@/lib/display-copy";
import Link from "next/link";
import { api, ApiError } from "@/lib/api";
import type { Schema } from "@/lib/contracts";
import { istDate, istTime, query, rupees, titleCase } from "@/lib/booking-ui";
import { BookingDateFilters, HistoryFilterActions, searchValue, type HistorySearch } from "./booking-history-filters";
import { Empty, Status } from "./operations-ui";

const pageSize = 25;
const states = ["held", "released", "refunded", "refund_pending", "refund_failed"] as const;
const cancellations = ["any", "operator", "admin"] as const;

export function ledgerFilters(search: HistorySearch) {
  const requested = searchValue(search.state);
  const state = states.find((value) => value === requested);
  const cancellation = cancellations.find((value) => value === searchValue(search.cancellation));
  const requestedOffset = Number(searchValue(search.offset) ?? 0);
  const offset = Number.isSafeInteger(requestedOffset) && requestedOffset >= 0 && requestedOffset <= 2_147_483_647
    ? requestedOffset : 0;
  return {
    offset,
    values: { state, cancellation, from_date: searchValue(search.from_date), to_date: searchValue(search.to_date) },
  };
}

export async function loadPaymentLedger(scope: "operator" | "admin", filters: ReturnType<typeof ledgerFilters>, token: string) {
  const endpoint = scope === "admin" ? "/api/v1/admin/payments" : "/api/v1/operator/wallet/entries";
  const request = query({ ...filters.values, offset: String(filters.offset), limit: String(pageSize + 1) });
  try {
    return { records: await api<Schema["PaymentRecord"][]>(`${endpoint}${request}`, {}, token) };
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 422) throw error;
    return { records: [], filterError: error.message };
  }
}

export function PaymentLedger({ records, filters, filterError, admin = false }: {
  records: Schema["PaymentRecord"][];
  filters: ReturnType<typeof ledgerFilters>;
  filterError?: string;
  admin?: boolean;
}) {
  const path = admin ? "/admin/payments" : "/operator/wallet";
  const { values, offset } = filters;
  const { state, cancellation } = values;
  const exportUrl = `/api/payment-ledger/${admin ? "admin" : "operator"}${query(values)}`;
  const hasNext = records.length > pageSize;
  return <section className="stack-list">
    <div className="card-heading">
      <h2>{admin ? "Booking payments" : "Booking earnings"}</h2>
      {!filterError && <a className="outline-button" href={exportUrl}>Download CSV</a>}
    </div>
    <form action={path} className="surface roomy history-filters" aria-label="Filter payment ledger">
      <div className="history-filter-fields">
        <label className="field-label">Escrow status
          <select className="field" name="state" defaultValue={state ?? ""}>
            <option value="">All payments</option>
            {states.map((value) => <option value={value} key={value}>{titleCase(value)}</option>)}
          </select>
        </label>
        <label className="field-label">Cancellations
          <select className="field" name="cancellation" defaultValue={cancellation ?? ""}>
            <option value="">All bookings</option><option value="any">Cancelled bookings</option>
            <option value="operator">Cancelled by operator</option><option value="admin">Cancelled by admin</option>
          </select>
        </label>
        <BookingDateFilters fromDate={values.from_date} toDate={values.to_date} />
      </div>
      <HistoryFilterActions resetHref={path} />
      {filterError && <p className="form-error" role="alert">{filterError}</p>}
    </form>
    {!filterError && (!records.length ? <Empty>No matching booking payments.</Empty> : <div className="surface table-scroll">
      <table aria-label="Booking earnings and escrow"><thead><tr>
        <th>Booking</th>{admin && <th>Operator</th>}<th>Gross</th><th>Commission at booking</th><th>Operator share at booking</th><th>Escrow</th>
      </tr></thead><tbody>{records.slice(0, pageSize).map((record) => <tr key={record.id}>
        <td><strong>{record.station_name}</strong><br />{istDate(record.confirmed_at)} · {istTime(record.confirmed_at)} IST<br />
          {admin ? <small>{record.id}</small> : <Link href={`/operator/bookings/${record.id}`}>View booking</Link>}
          {admin && record.payment_reference && <p className="booking-code">{record.payment_reference}</p>}</td>
        {admin && <td><Link href={`/admin/accounts/${record.operator_id}`}>{record.operator_name}</Link></td>}
        <td>{rupees(record.amount_paise)}</td><td>{rupees(record.commission_paise)}</td><td>{rupees(record.operator_share_paise)}</td>
        <td><Status status={record.escrow_status} />
          {record.refund_amount_paise != null && <p>{rupees(record.refund_amount_paise)} {record.escrow_status === "refunded" ? "refunded" : "refund amount"}</p>}
          {admin && record.refund_reference && <p className="booking-code">{record.refund_reference}</p>}
          {record.refunded_at && <small>{istDate(record.refunded_at)}</small>}
          {record.escrow_status === "released" && record.settled_at && <small>{istDate(record.settled_at)}</small>}
          {record.cancellation_reason && <div><p>{displayCopy(record.cancellation_reason)}</p>
            {record.cancelled_at && <small>Cancelled {istDate(record.cancelled_at)} · {istTime(record.cancelled_at)} IST
              {record.cancelled_by_role && ` · ${titleCase(record.cancelled_by_role)}`}</small>}
          </div>}</td>
      </tr>)}</tbody></table>
    </div>)}
    {!filterError && (offset > 0 || hasNext) && <nav className="inline-form" aria-label="Ledger pages">
      {offset > 0 && <Link className="outline-button" href={path + query({ ...values, offset: String(Math.max(0, offset - pageSize)) })}>Previous page</Link>}
      {hasNext && <Link className="outline-button" href={path + query({ ...values, offset: String(offset + pageSize) })}>Next page</Link>}
    </nav>}
  </section>;
}
