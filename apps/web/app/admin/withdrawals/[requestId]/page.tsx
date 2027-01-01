import { displayCopy } from "@/lib/display-copy";
import Link from "next/link";
import { notFound } from "next/navigation";
import { searchValue, type HistorySearch } from "@/app/booking-history-filters";
import { adminTool } from "@/app/operations-actions";
import { Empty, OperationsPage, Status } from "@/app/operations-ui";
import { WithdrawalList } from "@/app/withdrawal-history";
import { WorkflowForm } from "@/app/workflow-form";
import { api, ApiError, requireWorkspace } from "@/lib/api";
import { istDate, istTime, query, rupees, titleCase } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";

export default async function WithdrawalReviewPage({ params, searchParams }: {
  params: Promise<{ requestId: string }>;
  searchParams: Promise<HistorySearch>;
}) {
  const { account, token } = await requireWorkspace("admin");
  const { requestId } = await params;
  const cursor = searchValue((await searchParams).cursor);
  const current = `/admin/withdrawals/${encodeURIComponent(requestId)}` as const;
  let detail: Schema["WithdrawalReviewDetail"];
  try {
    detail = await api(`/api/v1${current}${query({ cursor })}`, {}, token);
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    if (error.status === 404 || (error.status === 422 && !cursor)) notFound();
    if (error.status !== 422) throw error;
    return <OperationsPage account={account} active="/admin/withdrawals" title="Withdrawal request">
      <p className="form-error" role="alert">{error.message}</p>
      <Link className="outline-button" href={current}>Open withdrawal request</Link>
    </OperationsPage>;
  }
  const row = detail.withdrawal;
  return <OperationsPage account={account} active="/admin/withdrawals" title="Withdrawal request">
    <div className="inline-form">
      <Link className="breadcrumb" href="/admin/withdrawals">← Withdrawal requests</Link>
      <Link className="outline-button" href={`/admin/audit${query({ target_id: row.id })}`}>View audit trail</Link>
    </div>
    <section className="surface roomy stack-list">
      <div className="card-heading"><h2>{rupees(row.amount_paise)}</h2><Status status={row.status} /></div>
      <p><Link href={`/admin/accounts/${row.operator_id}`}>{row.operator_name}</Link> · Requested{" "}
        <time dateTime={row.created_at}>{istDate(row.created_at)} · {istTime(row.created_at)} IST</time>
      </p>
      <dl className="review-facts">
        <div className="tinted-panel"><dt>Redeemable when requested</dt><dd>{rupees(row.balance_at_request_paise)}</dd></div>
        <div className="tinted-panel"><dt>Payout destination at request</dt><dd>{titleCase(row.payout_destination)}</dd></div>
      </dl>
      {row.payout_reference && <p className="booking-code">{row.payout_reference}</p>}
      {row.payout_status && <p>Payout status · {titleCase(row.payout_status)}{row.payout_provider && ` · ${titleCase(row.payout_provider)}`}</p>}
      {row.decided_at && <p>Reviewed {istDate(row.decided_at)} · {istTime(row.decided_at)} IST{detail.reviewer_name && ` · ${detail.reviewer_name}`}</p>}
      {row.reason && <p>{displayCopy(row.reason)}</p>}
      {row.status === "requested" && !row.payout_status && <WorkflowForm action={adminTool}>
        <input type="hidden" name="action" value="withdrawal" />
        <input type="hidden" name="id" value={row.id} />
        <label className="field-label">Decision reason
          <textarea className="field" name="reason" maxLength={600} rows={3} required />
        </label>
        <div className="inline-form">
          <button className="green-button" name="decision" value="paid">Approve payout</button>
          <button className="outline-button danger-button" name="decision" value="rejected">Reject request</button>
        </div>
      </WorkflowForm>}
    </section>
    <section className="stack-list" id="earlier-withdrawals">
      <h2>Earlier requests from this operator</h2>
      {detail.earlier_requests.length ? <WithdrawalList rows={detail.earlier_requests} admin />
        : <Empty>No earlier requests on this page.</Empty>}
      {(cursor || detail.older_cursor) && <nav className="inline-form" aria-label="Earlier withdrawal pages">
        {cursor && <Link className="outline-button" href={`${current}#earlier-withdrawals`}>First page of earlier requests</Link>}
        {detail.older_cursor && <Link className="outline-button" href={`${current}${query({ cursor: detail.older_cursor })}#earlier-withdrawals`}>Older requests</Link>}
      </nav>}
    </section>
  </OperationsPage>;
}
