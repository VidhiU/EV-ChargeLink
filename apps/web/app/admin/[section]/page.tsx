import Link from "next/link";
import { notFound } from "next/navigation";
import { api, requireWorkspace } from "@/lib/api";
import { istDate, istTime, query, rupees, titleCase } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";
import { adminTool } from "@/app/operations-actions";
import { AppealCards, Empty, OperationsPage, Status } from "@/app/operations-ui";
import type { Appeal } from "@/app/operations-ui";
import { ComplaintHistory } from "@/app/complaint-history";
import { WorkflowForm } from "@/app/workflow-form";
import { ledgerFilters, loadPaymentLedger, PaymentLedger } from "@/app/payment-ledger";
import type { HistorySearch } from "@/app/booking-history-filters";
import { companyDocuments, documentLabel, hostDocuments, TechnicalChecks } from "@/app/evidence-ui";
import { AuditHistory } from "../audit-history";
import { WithdrawalHistory } from "@/app/withdrawal-history";

type Verification = { id: string; station_name: string; outcome: string; confidence: number | null; risk: string | null;
  findings: string[]; model_version: string; completed_at: string | null; sampled: boolean; checks: Schema["EvidenceCheck"][];
  technical_checks: Schema["TechnicalCheck"][]; station_revision_id: string | null; charger_revision_id: string | null };

export default async function AdminPage({ params, searchParams }: {
  params: Promise<{section:string}>;
  searchParams: Promise<HistorySearch>;
}) {
  const { section } = await params;
  const { account, token } = await requireWorkspace("admin");
  if (section === "appeals") {
    const rows = await api<Appeal[]>("/api/v1/admin/appeals", {}, token);
    return <OperationsPage account={account} active="/admin/appeals" title="Listing appeals">
      <Link className="outline-button" href="/admin/reviews?view=appeals">Open appeal queue</Link>
      <AppealCards rows={rows} admin />
    </OperationsPage>;
  }
  if (section === "verification") {
    const [rows, settings] = await Promise.all([
      api<Verification[]>("/api/v1/admin/verification", {}, token),
      api<Schema["VerificationRules"]>("/api/v1/admin/verification/settings", {}, token),
    ]);
    return <OperationsPage account={account} active="/admin/verification" title="Verification oversight">
      <Link className="outline-button" href="/admin/verification/samples">Sampled approvals</Link>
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
          {row.risk && ` · ${titleCase(row.risk)} risk`}</p>
        <ul className="activity-list">{row.findings.map((finding, index) => <li key={index}>{finding}</li>)}</ul>
        <TechnicalChecks checks={row.technical_checks} />
        {row.checks?.length > 0 && <details className="edit-panel"><summary>Individual document checks ({row.checks.length})</summary>
          <ul className="activity-list">{row.checks.map((check, index) => <li key={index}>
            <div className="card-heading"><strong>{documentLabel(check.document_type)}</strong><Status status={check.outcome} /></div>
            <p>{check.explanation} · {titleCase(check.risk)} risk{check.confidence != null && ` · ${check.confidence}%`}</p>
          </li>)}</ul>
        </details>}
        <div className="inline-form">
          <Link className="outline-button" href={`/admin/audit${query({ target_id: row.station_revision_id ?? row.charger_revision_id ?? undefined })}`}>View audit trail</Link>
          {row.sampled && <Link className="outline-button" href={`/admin/verification/samples/${row.id}`}>View sampled approval</Link>}
        </div>
      </li>)}</ul>
    </OperationsPage>;
  }
  if (section === "complaints") {
    return <OperationsPage account={account} active="/admin/complaints" title="Complaint oversight">
      <Link className="outline-button" href="/admin/payments?cancellation=operator">Review operator cancellations</Link>
      <ComplaintHistory role="admin" token={token} search={await searchParams} path="/admin/complaints" />
    </OperationsPage>;
  }
  if (section === "payments") {
    const filters = ledgerFilters(await searchParams);
    const [summary, ledger, gateway] = await Promise.all([
      api<Schema["AdminMoneySummary"]>("/api/v1/admin/payments/summary", {}, token),
      loadPaymentLedger("admin", filters, token),
      api<Schema["GatewayOverview"]>("/api/v1/admin/payments/gateway", {}, token),
    ]);
    return <OperationsPage account={account} active="/admin/payments" title="Payments & escrow">
      <dl className="metrics">{[["Held in escrow", summary.held_paise], ["Commission earned", summary.commission_paise],
        ["Refunds issued", summary.refunded_paise], ["Refunds pending", summary.refund_pending_paise ?? 0],
        ["Refunds requiring review", summary.refund_failed_paise ?? 0], ["Paid out to operators", summary.paid_out_paise]].map(([label, amount]) =>
        <div className="surface roomy" key={label}><dt>{label}</dt><dd>{rupees(Number(amount))}</dd></div>)}</dl>
      <section className="surface roomy stack-list">
        <div className="card-heading"><h2>Test gateway reconciliation</h2>
          <Link className="outline-button" href="/admin/payments/exceptions">Payment exceptions</Link>
        </div>
        <p className="muted">Checkout · {titleCase(gateway.checkout_provider)} · Payouts · {titleCase(gateway.payout_provider)}</p>
        <dl className="booking-facts">
          <div><dt>Awaiting captures</dt><dd>{gateway.waiting_captures}</dd></div>
          <div><dt>Pending refunds</dt><dd>{gateway.pending_refunds}</dd></div>
          <div><dt>Failed refunds</dt><dd>{gateway.failed_refunds}</dd></div>
          <div><dt>Pending payouts</dt><dd>{gateway.pending_payouts}</dd></div>
        </dl>
        <details className="edit-panel"><summary>Recent gateway events ({gateway.events.length})</summary>
          {gateway.events.length ? <ul className="activity-list">{gateway.events.map((event, index) => <li key={`${event.received_at}-${index}`}>
            <div className="card-heading"><strong>{titleCase(event.event_type.replaceAll(".", "_"))}</strong><Status status={event.outcome} /></div>
            <p className="muted">{titleCase(event.provider)} · {istDate(event.received_at)} {istTime(event.received_at)} IST</p>
            {event.entity_reference && <p className="booking-code">{event.entity_reference}</p>}
          </li>)}</ul> : <p className="muted">Gateway events will appear here after the next test checkout.</p>}
        </details>
      </section>
      <PaymentLedger {...ledger} filters={filters} admin />
    </OperationsPage>;
  }
  if (section === "withdrawals") {
    return <OperationsPage account={account} active="/admin/withdrawals" title="Withdrawal requests">
      <Link className="outline-button" href="/admin/payments/exceptions?kind=payout">Payout exceptions</Link>
      <WithdrawalHistory role="admin" search={await searchParams} token={token} />
    </OperationsPage>;
  }
  if (section === "audit") {
    return <OperationsPage account={account} active="/admin/audit" title="Audit log">
      <AuditHistory search={await searchParams} token={token} />
    </OperationsPage>;
  }
  if (section !== "settings") notFound();
  const rules = await api<Schema["PlatformSettings"]>("/api/v1/admin/settings", {}, token);
  return <OperationsPage account={account} active="/admin/settings" title="Platform settings"><section className="surface roomy">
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
