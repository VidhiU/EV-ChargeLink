import Link from "next/link";
import { api, ApiError, requireWorkspace } from "@/lib/api";
import { istDate, query } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";
import { HistoryFilterActions, searchValue, type HistorySearch } from "@/app/booking-history-filters";
import { Empty, OperationsPage, Status } from "@/app/operations-ui";
import { listingStates, operatorTypes } from "./operator-labels";

const pageSize = 25;
const path = "/admin/accounts";

export default async function AccountDirectory({ searchParams }: { searchParams: Promise<HistorySearch> }) {
  const { account, token } = await requireWorkspace("admin");
  const search = await searchParams;
  const role = searchValue(search.role) === "operator" ? "operator" : "driver";
  const isOperator = role === "operator";
  const offset = searchValue(search.offset);
  const filters = {
    role, q: searchValue(search.q),
    email_status: searchValue(search.email_status),
    operator_type: isOperator ? searchValue(search.operator_type) : undefined,
    verification_status: isOperator ? searchValue(search.verification_status) : undefined,
    account_status: isOperator ? searchValue(search.account_status) : undefined,
  };
  let rows: Schema["AccountDirectoryEntry"][] = [];
  let errorMessage: string | undefined;
  try {
    rows = await api(`/api/v1/admin/accounts${query({ ...filters, offset, limit: String(pageSize + 1) })}`, {}, token);
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 422) throw error;
    errorMessage = error.message;
  }
  const hasNext = rows.length > pageSize;
  const start = Number(offset ?? 0);

  return <OperationsPage account={account} active={isOperator ? `${path}?role=operator` : path}
    title={isOperator ? "Operators & station governance" : "User directory"}>
    <nav className="inline-form" aria-label="Account directories">
      <Link className={isOperator ? "outline-button" : "green-button"} href={path} aria-current={isOperator ? undefined : "page"}>Drivers</Link>
      <Link className={isOperator ? "green-button" : "outline-button"} href={`${path}?role=operator`} aria-current={isOperator ? "page" : undefined}>Operators</Link>
    </nav>
    <form className="surface roomy history-filters" action={path} aria-label="Filter accounts">
      <input type="hidden" name="role" value={role} />
      <div className="history-filter-fields">
        <label className="field-label">Search by name or contact
          <input className="field" type="search" name="q" maxLength={120} defaultValue={filters.q} />
        </label>
        <label className="field-label">Email verification<select className="field" name="email_status" defaultValue={filters.email_status ?? ""}>
          <option value="">All emails</option><option value="verified">Verified</option><option value="unverified">Unverified</option>
        </select></label>
        {isOperator && <>
          <label className="field-label">Operator type
            <select className="field" name="operator_type" defaultValue={filters.operator_type ?? ""}>
              <option value="">All types</option>
              {Object.entries(operatorTypes).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
            </select>
          </label>
          <label className="field-label">Listing verification
            <select className="field" name="verification_status" defaultValue={filters.verification_status ?? ""}>
              <option value="">All verification statuses</option>
              {Object.entries(listingStates).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
            </select>
          </label>
          <label className="field-label">Account status
            <select className="field" name="account_status" defaultValue={filters.account_status ?? ""}>
              <option value="">All account statuses</option><option value="active">Active</option><option value="disabled">Disabled</option>
            </select>
          </label>
        </>}
      </div>
      <HistoryFilterActions resetHref={isOperator ? `${path}?role=operator` : path} />
      {errorMessage && <p className="form-error" role="alert">{errorMessage}</p>}
    </form>
    {!rows.length && !errorMessage && <Empty>No matching accounts.</Empty>}
    <ul className="stack-list">{rows.slice(0, pageSize).map((row) => <li className="surface row-card" key={row.id}>
      <div><h2>{row.company || row.display_name}</h2>{row.email && <p>{row.email} <span className={`badge ${row.email_verified_at ? "green" : "subtle"}`}>
        {row.email_verified_at ? "Email verified" : "Email unverified"}</span></p>}{row.phone && <p>{row.phone}</p>}
        {isOperator && <dl className="booking-facts">
          <div><dt>Operator type</dt><dd>{row.operator_type ? operatorTypes[row.operator_type] : "—"}</dd></div>
          <div><dt>Stations</dt><dd>{row.station_count}</dd></div>
          <div><dt>Listing verification</dt><dd>{row.verification_status ? listingStates[row.verification_status] : "—"}</dd></div>
          <div><dt>Account</dt><dd><Status status={row.account_status} /></dd></div>
        </dl>}
        {!isOperator && <dl className="booking-facts">
          <div><dt>Joined</dt><dd>{istDate(row.created_at)}</dd></div>
          <div><dt>Active vehicles</dt><dd>{row.vehicle_count}</dd></div>
          <div><dt>Bookings</dt><dd>{row.booking_count}</dd></div>
        </dl>}
      </div>
      <Link className="outline-button" href={`${path}/${row.id}`}>View details</Link>
    </li>)}</ul>
    {!errorMessage && (start > 0 || hasNext) && <nav className="inline-form" aria-label="Account directory pages">
      {start > 0 && <Link className="outline-button" href={`${path}${query({ ...filters, offset: String(Math.max(0, start - pageSize)) })}`}>Previous page</Link>}
      {hasNext && <Link className="outline-button" href={`${path}${query({ ...filters, offset: String(start + pageSize) })}`}>Next page</Link>}
    </nav>}
  </OperationsPage>;
}
