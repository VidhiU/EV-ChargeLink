import { displayCopy } from "@/lib/display-copy";
import Link from "next/link";
import { notFound } from "next/navigation";
import { adminTool } from "@/app/operations-actions";
import { Empty, OperationsPage, Status } from "@/app/operations-ui";
import { WorkflowForm } from "@/app/workflow-form";
import { api, ApiError, requireWorkspace } from "@/lib/api";
import { istDate, istTime, query, rupees, titleCase } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";

export default async function PaymentExceptionPage({ params }: { params: Promise<{ kind: string; caseId: string }> }) {
  const { account, token } = await requireWorkspace("admin");
  const { kind, caseId } = await params;
  if (kind !== "refund" && kind !== "payout") notFound();
  let item: Schema["PaymentExceptionDetail"];
  try {
    item = await api(`/api/v1/admin/payments/exceptions/${kind}/${encodeURIComponent(caseId)}`, {}, token);
  } catch (error) {
    if (error instanceof ApiError && (error.status === 404 || error.status === 422)) notFound();
    throw error;
  }

  return <OperationsPage account={account} active="/admin/payments" title={kind === "refund" ? "Refund case" : "Payout case"}>
    <div className="inline-form">
      <Link className="breadcrumb" href={`/admin/payments/exceptions${query({ kind })}`}>← Payment exceptions</Link>
      {kind === "payout" && <Link className="outline-button" href={`/admin/withdrawals/${item.id}`}>View withdrawal</Link>}
      {item.booking_id && <Link className="outline-button" href={`/admin/audit${query({ target_id: item.booking_id })}`}>View booking audit trail</Link>}
    </div>
    <section className="surface roomy stack-list">
      <div className="card-heading"><h2>{rupees(item.amount_paise)}</h2><Status status={item.status} /></div>
      <p><Link href={`/admin/accounts/${item.operator_id}`}>{item.operator_name}</Link> · {titleCase(item.provider)}</p>
      {item.reason && <p>{displayCopy(item.reason)}</p>}
      <dl className="review-facts">
        <div className="tinted-panel"><dt>Case ID</dt><dd className="booking-code">{item.id}</dd></div>
        <div className="tinted-panel"><dt>{kind === "refund" ? "Refund requested" : "Payout approved"}</dt>
          <dd>{istDate(item.opened_at)} · {istTime(item.opened_at)} IST</dd></div>
        <div className="tinted-panel"><dt>Provider reference</dt>
          <dd className="booking-code">{item.provider_reference ?? "Awaiting provider reference"}</dd></div>
        <div className="tinted-panel"><dt>Unsuccessful status checks</dt><dd>{item.failed_attempts}</dd></div>
        {item.payment_reference && <div className="tinted-panel"><dt>Original payment reference</dt>
          <dd className="booking-code">{item.payment_reference}</dd></div>}
        {item.refund_kind && <div className="tinted-panel"><dt>Refund type</dt>
          <dd>{item.refund_kind === "extra_capture" ? "Extra or late capture" : "Booking refund"}</dd></div>}
        {item.next_check_at && <div className="tinted-panel"><dt>Next status check</dt>
          <dd>{istDate(item.next_check_at)} · {istTime(item.next_check_at)} IST</dd></div>}
      </dl>
      {item.can_recheck && <WorkflowForm action={adminTool}>
        <input type="hidden" name="action" value="recheck-payment-exception" />
        <input type="hidden" name="kind" value={item.kind} />
        <input type="hidden" name="id" value={item.id} />
        <button className="outline-button" type="submit">Check payment status</button>
      </WorkflowForm>}
    </section>
    <section className="stack-list">
      <h2>Recent case activity</h2>
      {item.activity.length ? <ul className="stack-list">{item.activity.map((event) => (
        <li className="surface roomy" key={`${event.source}-${event.id}`}>
          <div className="card-heading">
            <strong>{event.source === "admin" ? "Payment status checked" : titleCase(event.action.replaceAll(".", "_"))}</strong>
            {event.outcome && <Status status={event.outcome} />}
          </div>
          <p className="muted">{event.actor_name ?? (event.source === "admin" ? "Admin" : titleCase(item.provider))} · {istDate(event.created_at)} {istTime(event.created_at)} IST</p>
          {event.observed_status && <p>Provider reported {titleCase(event.observed_status)}</p>}
        </li>
      ))}</ul> : <Empty>No payment updates recorded.</Empty>}
    </section>
  </OperationsPage>;
}
