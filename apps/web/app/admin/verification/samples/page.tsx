import Link from "next/link";
import { searchValue, type HistorySearch } from "@/app/booking-history-filters";
import { Empty, OperationsPage } from "@/app/operations-ui";
import { api, ApiError, requireWorkspace } from "@/lib/api";
import { istDate, istTime, query, titleCase } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";

const path = "/admin/verification/samples";

export default async function VerificationSamplesPage({ searchParams }: { searchParams: Promise<HistorySearch> }) {
  const { account, token } = await requireWorkspace("admin");
  const search = await searchParams;
  const status = searchValue(search.status) === "completed" ? "completed" : "pending";
  const cursor = searchValue(search.cursor);
  let results: Schema["VerificationSamplePage"] | undefined;
  let message: string | undefined;
  try {
    results = await api(`/api/v1${path}${query({ status, cursor })}`, {}, token);
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 422) throw error;
    message = error.message;
  }

  return <OperationsPage account={account} active="/admin/verification" title="Sampled approvals">
    <Link className="breadcrumb" href="/admin/verification">← Verification oversight</Link>
    <nav className="inline-form" aria-label="Sample review status">
      <Link className={status === "pending" ? "green-button" : "outline-button"} href={path}
        aria-current={status === "pending" ? "page" : undefined}>Awaiting audit</Link>
      <Link className={status === "completed" ? "green-button" : "outline-button"} href={`${path}?status=completed`}
        aria-current={status === "completed" ? "page" : undefined}>Completed audits</Link>
    </nav>
    {message && <p className="form-error" role="alert">{message}</p>}
    {results && (results.samples.length ? <ul className="stack-list">
      {results.samples.map((sample) => <li key={sample.id} className="surface row-card">
        <div>
          <h2>{sample.name}</h2>
          <p className="muted">{sample.operator_name} · {titleCase(sample.target)} · {istDate(sample.completed_at)} {istTime(sample.completed_at)} IST</p>
          {sample.audit_outcome && <p>{sample.audit_outcome === "revoked" ? "Approval revoked during audit" : "Audit completed"}</p>}
        </div>
        <Link className="outline-button" href={`${path}/${sample.id}`}>{sample.audit_outcome ? "View audit" : "Review sample"}</Link>
      </li>)}
    </ul> : <Empty>{status === "pending" ? "No sampled approvals awaiting audit." : "No completed sample audits yet."}</Empty>)}
    {(cursor || results?.older_cursor) && <nav className="inline-form" aria-label="Sample audit pages">
      {cursor && <Link className="outline-button" href={path + query({ status })}>Newest samples</Link>}
      {results?.older_cursor && <Link className="outline-button" href={path + query({ status, cursor: results.older_cursor })}>Older samples</Link>}
    </nav>}
  </OperationsPage>;
}
