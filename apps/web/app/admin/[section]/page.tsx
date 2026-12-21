import Link from "next/link";
import { notFound } from "next/navigation";
import { api, requireWorkspace } from "@/lib/api";
import { istDate, istTime, rupees, titleCase } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";
import { adminTool } from "@/app/operations-actions";
import { AppealCards, Empty, OperationsPage, Status } from "@/app/operations-ui";
import type { Appeal } from "@/app/operations-ui";
import { ComplaintHistory } from "@/app/complaint-history";
import { WorkflowForm } from "@/app/workflow-form";
import { ledgerFilters, PaymentLedger } from "@/app/payment-ledger";
import type { HistorySearch } from "@/app/booking-history-filters";
import { companyDocuments, documentLabel, hostDocuments } from "@/app/evidence-ui";

type AuditItem = { id: string; action: string; actor: string | null; actor_type: string; created_at: string; reason: string | null; target_id: string | null };
type Verification = { id: string; station_name: string; outcome: string; confidence: number | null; risk: string | null;
  findings: string[]; model_version: string; completed_at: string | null; sampled: boolean; checks: Schema["EvidenceCheck"][] };

export default async function AdminPage({ params, searchParams }: {
  params: Promise<{section:string}>;
  searchParams: Promise<HistorySearch>;
}) {
  const { section } = await params;
  const { account, token } = await requireWorkspace("admin");
  if (section === "appeals") {
    const rows = await api<Appeal[]>("/api/v1/admin/appeals", {}, token);
    return <OperationsPage account={account} title="Listing appeals"><AppealCards rows={rows} admin /></OperationsPage>;
  }
  if (section === "verification") {
    const [rows, settings] = await Promise.all([
      api<Verification[]>("/api/v1/admin/verification", {}, token),
      api<Schema["VerificationRules"]>("/api/v1/admin/verification/settings", {}, token),
    ]);
    return <OperationsPage account={account} title="Verification oversight">
      <section className="surface roomy"><h2>Synthetic verifier settings</h2>
        <p className="muted">Automatic decisions apply only to recognized demo fixtures. The first station, duplicate evidence and batches above the charger limit go to manual review.</p>
        <WorkflowForm action={adminTool}><input type="hidden" name="action" value="verification-settings" />
          <label><input name="auto_decisions" type="checkbox" defaultChecked={settings.auto_decisions} /> Allow automatic demo decisions</label>
          <div className="form-grid">
            <label className="field-label">Approval threshold<input className="field" name="approve_threshold" type="number" min="1" max="100" defaultValue={settings.approve_threshold} required /></label>
            <label className="field-label">Rejection threshold<input className="field" name="reject_threshold" type="number" min="0" max="99" defaultValue={settings.reject_threshold} required /></label>
            <label className="field-label">Audit sample (%)<input className="field" name="audit_percent" type="number" min="0" max="100" defaultValue={settings.audit_percent} required /></label>
            <label className="field-label">Minimum prior approvals<input className="field" name="prior_approvals" type="number" min="1" max="100" defaultValue={settings.prior_approvals} required /></label>
            <label className="field-label">Maximum chargers for automatic decisions<input className="field" name="max_auto_chargers" type="number" min="1" max="10" defaultValue={settings.max_auto_chargers} required /></label>
            <label className="field-label">Operator explanation detail<select className="field" name="operator_explanation_detail" defaultValue={settings.operator_explanation_detail}>
              <option value="summary">Short reason categories</option><option value="detailed">Detailed verification findings</option>
            </select></label>
          </div>
          <fieldset className="form-fields"><legend className="field-label">Required authorized company documents</legend>
            {companyDocuments.map((type) => <label className="checkbox-label" key={type}>
              <input type="checkbox" name="required_authorized_documents" value={type} defaultChecked={settings.required_authorized_documents?.includes(type)} /> {documentLabel(type)}
            </label>)}
          </fieldset>
          <fieldset className="form-fields"><legend className="field-label">Required private host documents</legend>
            {hostDocuments.map((type) => <label className="checkbox-label" key={type}>
              <input type="checkbox" name="required_private_documents" value={type} defaultChecked={settings.required_private_documents?.includes(type)} /> {documentLabel(type)}
            </label>)}
          </fieldset>
          <p className="muted">Changes apply to new submissions. Existing reviews retain their captured requirements, thresholds, batch limit and explanation policy.</p>
          <button className="green-button">Save verifier settings</button>
        </WorkflowForm>
      </section>
      {!rows.length && <Empty>No verification runs yet.</Empty>}
      <ul className="stack-list">{rows.map((row) => <li key={row.id} className="surface roomy">
        <div className="card-heading"><h2>{row.station_name}</h2><Status status={row.outcome} /></div>
        <p className="muted">{row.model_version}{row.confidence != null && ` · Confidence ${row.confidence}%`}
          {row.risk && ` · ${titleCase(row.risk)} risk`}{row.sampled && " · Sampled for audit"}</p>
        <ul className="activity-list">{row.findings.map((finding, index) => <li key={index}>{finding}</li>)}</ul>
        {row.checks?.length > 0 && <details className="edit-panel"><summary>Individual document checks ({row.checks.length})</summary>
          <ul className="activity-list">{row.checks.map((check, index) => <li key={index}>
            <div className="card-heading"><strong>{documentLabel(check.document_type)}</strong><Status status={check.outcome} /></div>
            <p>{check.explanation} · {titleCase(check.risk)} risk{check.confidence != null && ` · ${check.confidence}%`}</p>
          </li>)}</ul>
        </details>}
      </li>)}</ul>
    </OperationsPage>;
  }
  if (section === "complaints") {
    return <OperationsPage account={account} title="Complaint oversight">
      <Link className="outline-button" href="/admin/payments?cancellation=operator">Review operator cancellations</Link>
      <ComplaintHistory role="admin" token={token} search={await searchParams} path="/admin/complaints" />
    </OperationsPage>;
  }
  if (section === "payments") {
    const filters = ledgerFilters(await searchParams);
    const [summary, rows] = await Promise.all([
      api<Schema["AdminMoneySummary"]>("/api/v1/admin/payments/summary", {}, token),
      api<Schema["PaymentRecord"][]>(`/api/v1/admin/payments${filters.request}`, {}, token),
    ]);
    return <OperationsPage account={account} title="Payments & escrow">
      <dl className="metrics">{[["Held in escrow", summary.held_paise], ["Commission earned", summary.commission_paise],
        ["Refunds issued", summary.refunded_paise], ["Paid out to operators", summary.paid_out_paise]].map(([label, amount]) =>
        <div className="surface roomy" key={label}><dt>{label}</dt><dd>{rupees(Number(amount))}</dd></div>)}</dl>
      <PaymentLedger records={rows} filters={filters} admin />
    </OperationsPage>;
  }
  if (section === "withdrawals") {
    const rows = await api<Schema["AdminWithdrawalRecord"][]>("/api/v1/admin/withdrawals", {}, token);
    return <OperationsPage account={account} title="Withdrawal requests">
      {!rows.length && <Empty>No withdrawal requests yet.</Empty>}
      <ul className="stack-list">{rows.map((row) => <li key={row.id} className="surface roomy">
        <div className="card-heading"><h2>{row.operator_name} · {rupees(row.amount_paise)}</h2><Status status={row.status} /></div>
        <p>Redeemable at request: {rupees(row.balance_at_request_paise)}</p><p>{titleCase(row.payout_destination)} · Requested {istDate(row.created_at)}</p>
        {row.decided_at && <p>Processed {istDate(row.decided_at)} · {istTime(row.decided_at)} IST</p>}
        {row.payout_reference && <p className="booking-code">{row.payout_reference}</p>}{row.reason && <p>{row.reason}</p>}
        {row.status === "requested" && <WorkflowForm action={adminTool}><input type="hidden" name="action" value="withdrawal" />
          <input type="hidden" name="id" value={row.id} />
          <label className="field-label">Decision reason<input className="field" name="reason" maxLength={600} required /></label>
          <div className="inline-form"><button className="green-button" name="decision" value="paid">Mark demo payout paid</button>
            <button className="outline-button" name="decision" value="rejected">Reject</button></div>
        </WorkflowForm>}
      </li>)}</ul>
    </OperationsPage>;
  }
  if (section === "audit") {
    const rows = await api<AuditItem[]>("/api/v1/admin/audit", {}, token);
    return <OperationsPage account={account} title="Audit log">
      {!rows.length && <Empty>No audit entries yet.</Empty>}
      <ul className="stack-list">{rows.map((row) => <li className="surface row-card" key={row.id}>
        <div><strong>{titleCase(row.action)}</strong><p>{row.actor || titleCase(row.actor_type)} · {istDate(row.created_at)} {istTime(row.created_at)} IST</p>
          {row.reason && <p>{row.reason}</p>}</div>{row.target_id && <code>{row.target_id}</code>}
      </li>)}</ul>
    </OperationsPage>;
  }
  if (section !== "settings") notFound();
  const rules = await api<Schema["PlatformSettings"]>("/api/v1/admin/settings", {}, token);
  return <OperationsPage account={account} title="Platform settings"><section className="surface roomy">
    <p className="muted">Booking prices and timing are recorded when a driver starts checkout.</p>
    <WorkflowForm action={adminTool}><input type="hidden" name="action" value="settings" />
      <div className="form-grid">
        <label className="field-label">Commission (%)<input className="field" name="commission_percent" type="number" step=".01" min="0" max="100" defaultValue={rules.commission_bps / 100} required /></label>
        <label className="field-label">Payment hold (minutes)<input className="field" name="hold_minutes" type="number" min="1" max="60" defaultValue={rules.hold_minutes} required /></label>
        <label className="field-label">Escrow after slot (hours)<input className="field" name="escrow_hours" type="number" min="1" max="168" defaultValue={rules.escrow_hours} required /></label>
        <label className="field-label">Advance booking (days)<input className="field" name="advance_days" type="number" min="1" max="90" defaultValue={rules.advance_days} required /></label>
        <label className="field-label">Complaint escalation (hours)<input className="field" name="escalation_hours" type="number" min="1" max="168" defaultValue={rules.escalation_hours} required /></label>
        <label className="field-label">Minimum withdrawal (₹)<input className="field" name="minimum" type="number" min=".01" step=".01" defaultValue={rules.minimum_withdrawal_paise / 100} required /></label>
      </div>
      <button className="green-button">Save settings</button>
    </WorkflowForm>
  </section></OperationsPage>;
}
