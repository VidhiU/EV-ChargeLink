import Link from "next/link";
import { api, ApiError } from "@/lib/api";
import { query, titleCase } from "@/lib/booking-ui";
import type { Role } from "@/lib/contracts";
import { BookingDateFilters, HistoryFilterActions, searchValue, type HistorySearch } from "./booking-history-filters";
import { ComplaintCards, Empty, type Complaint } from "./operations-ui";

const pageSize = 25;
const statuses = ["raised", "under_review", "rejected", "resolved", "withdrawn"];
const categories = ["charger_fault", "operator_unavailable", "other"];

export async function ComplaintHistory({ role, token, search, path, stationId, stationView = false }: {
  role: Role;
  token: string;
  search: HistorySearch;
  path: string;
  stationId?: string;
  stationView?: boolean;
}) {
  const filters = {
    q: searchValue(search.q), status: searchValue(search.status), category: searchValue(search.category),
    assigned_to: searchValue(search.assigned_to), from_date: searchValue(search.from_date), to_date: searchValue(search.to_date),
  };
  const requestedOffset = Number(searchValue(search.offset) ?? 0);
  const offset = Number.isSafeInteger(requestedOffset) && requestedOffset >= 0 && requestedOffset <= 2_147_483_647
    ? requestedOffset : 0;
  const fixed = { view: stationView ? "complaints" : undefined };
  let items: Complaint[] = [];
  let error: string | undefined;
  try {
    items = await api(`/api/v1/complaints${query({ ...filters, station_id: stationId, offset: String(offset), limit: String(pageSize + 1) })}`, {}, token);
  } catch (failure) {
    if (!(failure instanceof ApiError) || failure.status !== 422) throw failure;
    error = failure.message;
  }
  const link = (next: number) => path + query({ ...fixed, ...filters, offset: next ? String(next) : undefined });
  return <div className="stack-list">
    <form action={path} className="surface roomy history-filters" aria-label="Filter complaints">
      {stationView && <input type="hidden" name="view" value="complaints" />}
      <div className="history-filter-fields">
        <label className="field-label">Search
          <input className="field" type="search" name="q" maxLength={120} defaultValue={filters.q} placeholder="Station or booking reference" />
        </label>
        <label className="field-label">Complaint status
          <select className="field" name="status" defaultValue={filters.status ?? ""}>
            <option value="">All statuses</option>
            {statuses.map((status) => <option value={status} key={status}>{titleCase(status)}</option>)}
          </select>
        </label>
        <label className="field-label">Category
          <select className="field" name="category" defaultValue={filters.category ?? ""}>
            <option value="">All categories</option>
            {categories.map((category) => <option value={category} key={category}>{titleCase(category)}</option>)}
          </select>
        </label>
        <label className="field-label">Assigned to
          <select className="field" name="assigned_to" defaultValue={filters.assigned_to ?? ""}>
            <option value="">Everyone</option><option value="operator">Operator</option><option value="admin">Admin</option>
          </select>
        </label>
        <BookingDateFilters fromDate={filters.from_date} toDate={filters.to_date} />
      </div>
      <HistoryFilterActions resetHref={path + query(fixed)} />
      {error && <p className="form-error" role="alert">{error}</p>}
    </form>
    {!error && <>
      {items.length ? <ComplaintCards items={items.slice(0, pageSize)} role={role} /> :
        <Empty>{Object.values(filters).some(Boolean) || offset ? "No matching complaints." : "No charging complaints yet."}</Empty>}
      {(offset > 0 || items.length > pageSize) && <nav className="inline-form" aria-label="Complaint history pages">
        {offset > 0 && <Link className="outline-button" href={link(Math.max(0, offset - pageSize))}>Previous page</Link>}
        {items.length > pageSize && <Link className="outline-button" href={link(offset + pageSize)}>Next page</Link>}
      </nav>}
    </>}
  </div>;
}
