import Link from "next/link";
import { HistoryFilterActions, searchValue, type HistorySearch } from "@/app/booking-history-filters";
import { Empty, OperationsPage, Status } from "@/app/operations-ui";
import { api, ApiError, requireWorkspace } from "@/lib/api";
import { istDate, istTime, query, rupees, titleCase } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";

const path = "/admin/payments/exceptions";

export default async function PaymentExceptionsPage({ searchParams }: { searchParams: Promise<HistorySearch> }) {
  const { account, token } = await requireWorkspace("admin");
  const search = await searchParams;
  const filters = { kind: searchValue(search.kind), q: searchValue(search.q) };
  const cursor = searchValue(search.cursor);
  let page: Schema["PaymentExceptionPage"] | undefined;
  let message: string | undefined;
  try {
    page = await api(`/api/v1${path}${query({ ...filters, cursor })}`, {}, token);
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 422) throw error;
    message = error.message;
  }
  return <OperationsPage account={account} active="/admin/payments" title="Payment exceptions">
    <Link className="breadcrumb" href="/admin/payments">← Payments &amp; escrow</Link>
    <p className="muted">Review failed test refunds and payouts still queued or processing after 15 minutes or three failed checks.</p>
    <form action={path} className="surface roomy history-filters" aria-label="Filter payment exceptions">
      <div className="history-filter-fields">
        <label className="field-label">Case type
          <select className="field" name="kind" defaultValue={filters.kind ?? ""}>
            <option value="">All cases</option><option value="refund">Failed refunds</option><option value="payout">Stuck payouts</option>
          </select>
        </label>
        <label className="field-label">Search cases
          <input className="field" type="search" name="q" maxLength={120} defaultValue={filters.q} placeholder="Operator, booking or reference" />
        </label>
      </div>
      <HistoryFilterActions resetHref={path} />
      {message && <p className="form-error" role="alert">{message}</p>}
    </form>
    {page && (page.cases.length ? <ul className="stack-list">
      {page.cases.map((item) => <li className="surface row-card" key={`${item.kind}-${item.id}`}>
        <div>
          <h2>{item.kind === "refund" ? "Refund" : "Payout"} · {rupees(item.amount_paise)}</h2>
          <p>{item.operator_name} · {titleCase(item.provider)}</p>
          <p className="muted">{istDate(item.opened_at)} · {istTime(item.opened_at)} IST</p>
          {item.provider_reference && <p className="booking-code">{item.provider_reference}</p>}
        </div>
        <div className="inline-form"><Status status={item.status} />
          <Link className="outline-button" href={`${path}/${item.kind}/${item.id}`}>Review case</Link></div>
      </li>)}
    </ul> : <Empty>No open payment exceptions match this view.</Empty>)}
    {page && (cursor || page.older_cursor) && <nav className="inline-form" aria-label="Payment exception pages">
      {cursor && <Link className="outline-button" href={path + query(filters)}>First page</Link>}
      {page.older_cursor && <Link className="outline-button" href={path + query({ ...filters, cursor: page.older_cursor })}>Older cases</Link>}
    </nav>}
  </OperationsPage>;
}
