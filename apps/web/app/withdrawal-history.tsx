import { displayCopy } from "@/lib/display-copy";
import Link from "next/link";
import { HistoryFilterActions, searchValue, type HistorySearch } from "@/app/booking-history-filters";
import { Empty, Status } from "@/app/operations-ui";
import { api, ApiError } from "@/lib/api";
import { istDate, istTime, query, rupees, titleCase } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";

type Withdrawal = Schema["WithdrawalRecord"] & { operator_name?: string };

export function WithdrawalList({ rows, admin = false }: { rows: Withdrawal[]; admin?: boolean }) {
  return <ul className="stack-list">{rows.map((row) => <li className="surface row-card" key={row.id}>
    <div>
      <h3>{row.operator_name ? `${row.operator_name} · ` : ""}{rupees(row.amount_paise)}</h3>
      <p className="muted">Requested {istDate(row.created_at)} · {istTime(row.created_at)} IST · {titleCase(row.payout_destination)}</p>
      {row.decided_at && <p>Reviewed {istDate(row.decided_at)} · {istTime(row.decided_at)} IST</p>}
      {row.payout_status && <p className="muted">Gateway · {titleCase(row.payout_status)}</p>}
      {row.payout_reference && <p className="booking-code">{row.payout_reference}</p>}
      {row.reason && <p>{displayCopy(row.reason)}</p>}
      {admin && <Link className="outline-button" href={`/admin/withdrawals/${row.id}`}>
        {row.status === "requested" ? "Review request" : "View request"}
      </Link>}
    </div>
    <Status status={row.status} />
  </li>)}</ul>;
}

export async function WithdrawalHistory({ role, search, token }: {
  role: "admin" | "operator"; search: HistorySearch; token: string;
}) {
  const admin = role === "admin";
  const path = admin ? "/admin/withdrawals" : "/operator/withdrawals";
  const status = searchValue(search.status) || (admin ? "requested" : "all");
  const q = admin ? searchValue(search.q) : undefined;
  const cursor = searchValue(search.cursor);
  const filters = { status, q };
  const request = query({ q, status: status === "all" ? undefined : status, cursor });
  let page: Schema["AdminWithdrawalPage"] | Schema["OperatorWithdrawalPage"] | undefined;
  let filterError: string | undefined;
  try {
    page = await api(`/api/v1${path}/history${request}`, {}, token);
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 422) throw error;
    filterError = error.message;
  }

  return <section className="stack-list">
    <form action={path} className="surface roomy history-filters" aria-label="Filter withdrawals">
      <div className="history-filter-fields">
        <label className="field-label">Status
          <select className="field" name="status" defaultValue={status}>
            <option value="all">All requests</option>
            <option value="requested">Requested</option>
            <option value="paid">Paid</option>
            <option value="rejected">Rejected</option>
          </select>
        </label>
        {admin && <label className="field-label">Search requests
          <input className="field" type="search" name="q" maxLength={120} defaultValue={q}
            placeholder="Operator or reference" />
        </label>}
      </div>
      <HistoryFilterActions resetHref={path} />
      {filterError && <p className="form-error" role="alert">{filterError}</p>}
    </form>
    {page && (page.withdrawals.length ? <WithdrawalList rows={page.withdrawals} admin={admin} />
      : <Empty>No withdrawal requests match this view.</Empty>)}
    {page && (cursor || page.older_cursor) && <nav className="inline-form" aria-label="Withdrawal history pages">
      {cursor && <Link className="outline-button" href={path + query(filters)}>Newest requests</Link>}
      {page.older_cursor && <Link className="outline-button" href={path + query({ ...filters, cursor: page.older_cursor })}>Older requests</Link>}
    </nav>}
  </section>;
}
