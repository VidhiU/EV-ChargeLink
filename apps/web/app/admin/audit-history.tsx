import Link from "next/link";
import { BookingDateFilters, HistoryFilterActions, searchValue, type HistorySearch } from "@/app/booking-history-filters";
import { Empty, Status } from "@/app/operations-ui";
import { api, ApiError } from "@/lib/api";
import { istDate, istTime, query, titleCase } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";

const path = "/admin/audit";
const sourceLabels: Record<Schema["AuditHistoryEntry"]["source"], string> = {
  admin: "Admin", operator: "Operator", driver: "Driver", ai: "AI verifier", system: "System", user: "Unknown account",
};

export async function AuditHistory({ search, token }: { search: HistorySearch; token: string }) {
  const filters = {
    q: searchValue(search.q),
    source: searchValue(search.source),
    target_id: searchValue(search.target_id),
    from_date: searchValue(search.from_date),
    to_date: searchValue(search.to_date),
  };
  const cursor = searchValue(search.cursor);
  let page: Schema["AuditHistoryPage"] | undefined;
  let filterError: string | undefined;
  try {
    page = await api(`/api/v1/admin/audit/history${query({ ...filters, cursor })}`, {}, token);
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 422) throw error;
    filterError = error.message;
  }

  return <section className="stack-list">
    <form action={path} className="surface roomy history-filters" aria-label="Filter audit log">
      {filters.target_id && <>
        <input type="hidden" name="target_id" value={filters.target_id} />
        <div className="inline-form">
          <span>Target <code>{filters.target_id}</code></span>
          <Link className="outline-button" href={path + query({ ...filters, target_id: undefined })}>Clear target</Link>
        </div>
      </>}
      <div className="history-filter-fields">
        <label className="field-label">Search audit events
          <input className="field" type="search" name="q" maxLength={120} defaultValue={filters.q} placeholder="Action, actor, reason or reference" />
        </label>
        <label className="field-label">Source
          <select className="field" name="source" defaultValue={filters.source ?? ""}>
            <option value="">All sources</option>
            {Object.entries(sourceLabels).map(([source, label]) => <option value={source} key={source}>{label}</option>)}
          </select>
        </label>
        <BookingDateFilters fromDate={filters.from_date} toDate={filters.to_date} />
      </div>
      <HistoryFilterActions resetHref={path} />
      {filterError && <p className="form-error" role="alert">{filterError}</p>}
    </form>
    {page && (page.entries.length ? <ul className="stack-list">
      {page.entries.map((entry) => <li className="surface roomy stack-list" key={entry.id}><AuditEvent entry={entry} /></li>)}
    </ul> : <Empty>No matching audit events.</Empty>)}
    {page && (cursor || page.older_cursor) && <nav className="inline-form" aria-label="Audit history pages">
      {cursor && <Link className="outline-button" href={path + query(filters)}>Newest entries</Link>}
      {page.older_cursor && <Link className="outline-button" href={path + query({ ...filters, cursor: page.older_cursor })}>Older entries</Link>}
    </nav>}
  </section>;
}

function AuditEvent({ entry }: { entry: Schema["AuditHistoryEntry"] }) {
  const data = entry.data;
  const outcome = typeof data.outcome === "string" ? data.outcome : undefined;
  const model = typeof data.model === "string" ? data.model : undefined;
  const confidence = typeof data.confidence === "number" ? data.confidence : undefined;
  const risk = typeof data.risk === "string" ? data.risk : undefined;
  const findings = Array.isArray(data.findings)
    ? data.findings.filter((item): item is string => typeof item === "string" && item !== entry.reason) : [];
  const verification = entry.source === "ai";
  return <>
    <div className="card-heading">
      <h2>{titleCase(entry.action)}</h2>
      {verification && outcome && <Status status={outcome} />}
    </div>
    <p className="muted">{entry.actor_name ? `${entry.actor_name} · ${sourceLabels[entry.source]}` : sourceLabels[entry.source]} ·{" "}
      <time dateTime={entry.created_at}>{istDate(entry.created_at)} {istTime(entry.created_at)} IST</time>
    </p>
    {entry.reason && <p>{entry.reason}</p>}
    {entry.target_id && <p>Target{" "}<Link href={path + query({ target_id: entry.target_id })}><code>{entry.target_id}</code></Link></p>}
    {verification && (model || confidence != null || risk || data.sampled === true) && <div className="inline-form">
      {model && <span>Model {model}</span>}
      {confidence != null && <span>Confidence {confidence}%</span>}
      {risk && <span>{titleCase(risk)} risk</span>}
      {data.sampled === true && <span>Sampled for audit</span>}
    </div>}
    {verification && findings.length > 0 && <ul className="activity-list">
      {findings.map((finding, index) => <li key={index}>{finding}</li>)}
    </ul>}
    {Object.keys(data).length > 0 && <details className="edit-panel">
      <summary>Recorded data</summary>
      <pre className="audit-data">{JSON.stringify(data, null, 2)}</pre>
    </details>}
  </>;
}
