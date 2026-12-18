import Link from "next/link";
import type { Schema } from "@/lib/contracts";
import { istDate, istTime, query, rupees, titleCase } from "@/lib/booking-ui";
import { HistoryFilterActions, searchValue, type HistorySearch } from "./booking-history-filters";
import { Empty, Status } from "./operations-ui";

const pageSize = 25;
const states = ["held", "released", "refunded"] as const;

export function ledgerFilters(search: HistorySearch) {
  const requested = searchValue(search.state);
  const state = states.find((value) => value === requested);
  const requestedOffset = Number(searchValue(search.offset) ?? 0);
  const offset = Number.isSafeInteger(requestedOffset) && requestedOffset >= 0 && requestedOffset <= 2_147_483_647
    ? requestedOffset : 0;
  return { state, offset, request: query({ state, offset: String(offset), limit: String(pageSize + 1) }) };
}

export function PaymentLedger({ records, filters, admin = false }: {
  records: Schema["PaymentRecord"][];
  filters: ReturnType<typeof ledgerFilters>;
  admin?: boolean;
}) {
  const path = admin ? "/admin/payments" : "/operator/wallet";
  const { state, offset } = filters;
  const hasNext = records.length > pageSize;
  return <section className="stack-list">
    <h2>{admin ? "Booking payments" : "Booking earnings"}</h2>
    <form action={path} className="surface roomy history-filters" aria-label="Filter payment ledger">
      <label className="field-label">Escrow status
        <select className="field" name="state" defaultValue={state ?? ""}>
          <option value="">All payments</option>
          {states.map((value) => <option value={value} key={value}>{titleCase(value)}</option>)}
        </select>
      </label>
      <HistoryFilterActions resetHref={path} />
    </form>
    {!records.length ? <Empty>No matching booking payments.</Empty> : <div className="surface table-scroll">
      <table aria-label="Booking earnings and escrow"><thead><tr>
        <th>Booking</th>{admin && <th>Operator</th>}<th>Gross</th><th>Commission at booking</th><th>Operator share at booking</th><th>Escrow</th>
      </tr></thead><tbody>{records.slice(0, pageSize).map((record) => <tr key={record.id}>
        <td><strong>{record.station_name}</strong><br />{istDate(record.confirmed_at)} · {istTime(record.confirmed_at)} IST<br />
          {admin ? <small>{record.id}</small> : <Link href={`/operator/bookings/${record.id}`}>View booking</Link>}</td>
        {admin && <td><Link href={`/admin/accounts/${record.operator_id}`}>{record.operator_name}</Link></td>}
        <td>{rupees(record.amount_paise)}</td><td>{rupees(record.commission_paise)}</td><td>{rupees(record.operator_share_paise)}</td>
        <td><Status status={record.escrow_status} />
          {record.refund_amount_paise != null && <p>{rupees(record.refund_amount_paise)} refunded</p>}
          {record.refunded_at && <small>{istDate(record.refunded_at)}</small>}
          {record.escrow_status === "released" && record.settled_at && <small>{istDate(record.settled_at)}</small>}
          {record.cancellation_reason && <p>{record.cancellation_reason}</p>}</td>
      </tr>)}</tbody></table>
    </div>}
    {(offset > 0 || hasNext) && <nav className="inline-form" aria-label="Ledger pages">
      {offset > 0 && <Link className="outline-button" href={path + query({ state, offset: String(Math.max(0, offset - pageSize)) })}>Previous page</Link>}
      {hasNext && <Link className="outline-button" href={path + query({ state, offset: String(offset + pageSize) })}>Next page</Link>}
    </nav>}
  </section>;
}
