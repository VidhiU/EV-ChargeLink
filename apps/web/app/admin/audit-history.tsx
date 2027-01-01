import Link from "next/link";
import { BookingDateFilters, HistoryFilterActions, searchValue, type HistorySearch } from "@/app/booking-history-filters";
import { Empty, Status } from "@/app/operations-ui";
import { api, ApiError } from "@/lib/api";
import { istDate, istTime, query, rupees, titleCase } from "@/lib/booking-ui";
import { displayCopy } from "@/lib/display-copy";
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
          <span>Record reference <code>{filters.target_id}</code></span>
          <Link className="outline-button" href={path + query({ ...filters, target_id: undefined })}>Clear reference</Link>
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
  const confidence = typeof data.confidence === "number" ? data.confidence : undefined;
  const risk = typeof data.risk === "string" ? data.risk : undefined;
  const findings = Array.isArray(data.findings)
    ? data.findings.filter((item): item is string => typeof item === "string" && item !== entry.reason) : [];
  const verification = entry.source === "ai";
  const details: [string, string][] = [];
  if (typeof data.amount_paise === "number") details.push(["Amount", rupees(data.amount_paise)]);
  if (typeof data.reference === "string") details.push(["Transaction reference", data.reference]);
  if (typeof data.provider_status === "string") details.push(["Payment status", titleCase(data.provider_status)]);
  if (typeof data.status === "string") details.push(["Review status", titleCase(data.status)]);
  if (typeof data.commission_bps === "number") details.push(["Commission", `${data.commission_bps / 100}%`]);
  if (typeof data.escrow_hours === "number") details.push(["Escrow period", `${data.escrow_hours} hours`]);
  if (typeof data.hold_minutes === "number") details.push(["Reservation hold", `${data.hold_minutes} minutes`]);
  if (typeof data.advance_days === "number") details.push(["Advance bookings", `${data.advance_days} days`]);
  if (typeof data.minimum_withdrawal_paise === "number") details.push(["Minimum withdrawal", rupees(data.minimum_withdrawal_paise)]);
  if (typeof data.escalation_hours === "number") details.push(["Complaint escalation window", `${data.escalation_hours} hours`]);
  if (typeof data.auto_decisions === "boolean") details.push(["Automatic listing approval", data.auto_decisions ? "Enabled" : "Disabled"]);
  if (typeof data.audit_percent === "number") details.push(["Approval audit share", `${data.audit_percent}%`]);
  if (typeof data.session_count === "number") details.push(["Signed-out sessions", String(data.session_count)]);
  if (typeof data.audit_outcome === "string") details.push(["Audit outcome", titleCase(data.audit_outcome)]);
  return <>
    <div className="card-heading">
      <h2>{titleCase(entry.action)}</h2>
      {verification && outcome && <Status status={outcome} />}
    </div>
    <p className="muted">{entry.actor_name ? `${entry.actor_name} · ${sourceLabels[entry.source]}` : sourceLabels[entry.source]} ·{" "}
      <time dateTime={entry.created_at}>{istDate(entry.created_at)} {istTime(entry.created_at)} IST</time>
    </p>
    {entry.reason && <p>{displayCopy(entry.reason)}</p>}
    {entry.target_id && <p>Record reference{" "}<Link href={path + query({ target_id: entry.target_id })}><code>{entry.target_id}</code></Link></p>}
    {verification && (confidence != null || risk || data.sampled === true) && <div className="inline-form">
      {confidence != null && <span>Confidence {confidence}%</span>}
      {risk && <span>{titleCase(risk)} risk</span>}
      {data.sampled === true && <span>Sampled for audit</span>}
    </div>}
    {verification && findings.length > 0 && <ul className="activity-list">
      {findings.map((finding, index) => <li key={index}>{displayCopy(finding)}</li>)}
    </ul>}
    {details.length > 0 && <details className="edit-panel">
      <summary>Activity details</summary>
      <dl className="booking-facts">{details.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
    </details>}
  </>;
}
