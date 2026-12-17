import Link from "next/link";
import { notFound } from "next/navigation";
import { api, requireWorkspace } from "@/lib/api";
import { istDate, istTime, rupees, titleCase } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";
import { adminTool } from "@/app/operations-actions";
import { AppealCards, ComplaintCards, Empty, OperationsPage, Status } from "@/app/operations-ui";
import type { Appeal, Complaint } from "@/app/operations-ui";
import { WorkflowForm } from "@/app/workflow-form";

type AccountItem = { id: string; display_name: string; email: string | null; phone: string | null; company: string | null; station_count: number };
type AuditItem = { id: string; action: string; actor: string | null; actor_type: string; created_at: string; reason: string | null; target_id: string | null };
type Payout = { id: string; operator_name: string; amount_paise: number; balance_at_request_paise: number; status: string; reason: string | null };
type Payment = { id: string; station_name: string; operator_name: string; amount_paise: number; commission_paise: number;
  escrow_status: string; cancellation_reason: string | null; confirmed_at: string };
type Verification = { id: string; station_name: string; outcome: string; confidence: number | null; risk: string | null;
  findings: string[]; model_version: string; completed_at: string | null; sampled: boolean };

export default async function AdminPage({ params, searchParams }: {
  params: Promise<{section:string}>;
  searchParams: Promise<{ role?: string; q?: string }>;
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
        <p className="muted">Automatic decisions apply only to recognized demo fixtures. The first station and duplicate evidence go to manual review.</p>
        <WorkflowForm action={adminTool}><input type="hidden" name="action" value="verification-settings" />
          <label><input name="auto_decisions" type="checkbox" defaultChecked={settings.auto_decisions} /> Allow automatic demo decisions</label>
          <div className="form-grid">
            <label className="field-label">Approval threshold<input className="field" name="approve_threshold" type="number" min="1" max="100" defaultValue={settings.approve_threshold} required /></label>
            <label className="field-label">Rejection threshold<input className="field" name="reject_threshold" type="number" min="0" max="99" defaultValue={settings.reject_threshold} required /></label>
            <label className="field-label">Audit sample (%)<input className="field" name="audit_percent" type="number" min="0" max="100" defaultValue={settings.audit_percent} required /></label>
            <label className="field-label">Minimum prior approvals<input className="field" name="prior_approvals" type="number" min="1" max="100" defaultValue={settings.prior_approvals} required /></label>
          </div>
          <button className="green-button">Save verifier settings</button>
        </WorkflowForm>
      </section>
      {!rows.length && <Empty>No verification runs yet.</Empty>}
      <ul className="stack-list">{rows.map((row) => <li key={row.id} className="surface roomy">
        <div className="card-heading"><h2>{row.station_name}</h2><Status status={row.outcome} /></div>
        <p className="muted">{row.model_version}{row.confidence != null && ` · Confidence ${row.confidence}%`}
          {row.risk && ` · ${titleCase(row.risk)} risk`}{row.sampled && " · Sampled for audit"}</p>
        <ul className="activity-list">{row.findings.map((finding, index) => <li key={index}>{finding}</li>)}</ul>
      </li>)}</ul>
    </OperationsPage>;
  }
  if (section === "complaints") {
    const complaints = await api<Complaint[]>("/api/v1/complaints", {}, token);
    return <OperationsPage account={account} title="Complaint oversight"><ComplaintCards items={complaints} role="admin" /></OperationsPage>;
  }
  if (section === "accounts") {
    const filters = await searchParams;
    const role = filters.role === "operator" ? "operator" : "driver";
    const search = new URLSearchParams({ role, q: filters.q ?? "" });
    const rows = await api<AccountItem[]>(`/api/v1/admin/accounts?${search}`, {}, token);
    return <OperationsPage account={account} title={role === "operator" ? "Operators & station governance" : "User directory"}>
      <form className="inline-form"><input className="field" type="search" name="q" aria-label="Search accounts" defaultValue={filters.q} />
        <select className="field" name="role" aria-label="Account type" defaultValue={role}><option value="driver">Drivers</option><option value="operator">Operators</option></select>
        <button className="outline-button">Search</button></form>
      {!rows.length && <Empty>No matching accounts.</Empty>}
      <ul className="stack-list">{rows.map((row) => <li className="surface row-card" key={row.id}>
        <div><h2>{row.company || row.display_name}</h2><p>{row.email || row.phone}</p>
          {role === "operator" && <p>{row.station_count} stations</p>}</div>
        <Link className="outline-button" href={`/admin/accounts/${row.id}`}>View details</Link>
      </li>)}</ul>
    </OperationsPage>;
  }
  if (section === "payments") {
    const rows = await api<Payment[]>("/api/v1/admin/payments", {}, token);
    return <OperationsPage account={account} title="Payments & escrow">
      <dl className="metrics">{["held","released","refunded"].map((state) => <div className="surface roomy" key={state}>
        <dt>{titleCase(state)}</dt><dd>{rupees(rows.filter((row) => row.escrow_status === state).reduce((total,row) => total + row.amount_paise,0))}</dd></div>)}</dl>
      <div className="surface table-scroll"><table><thead><tr><th>Station</th><th>Payment</th><th>Commission</th><th>Escrow</th></tr></thead>
        <tbody>{rows.map((row) => <tr key={row.id}><td>{row.station_name}<br />{row.operator_name}</td>
          <td>{rupees(row.amount_paise)}<br />{istDate(row.confirmed_at)}</td><td>{rupees(row.commission_paise)}</td>
          <td><Status status={row.escrow_status} />{row.cancellation_reason && <p>{row.cancellation_reason}</p>}</td></tr>)}</tbody></table></div>
    </OperationsPage>;
  }
  if (section === "withdrawals") {
    const rows = await api<Payout[]>("/api/v1/admin/withdrawals", {}, token);
    return <OperationsPage account={account} title="Withdrawal requests">
      {!rows.length && <Empty>No withdrawal requests yet.</Empty>}
      <ul className="stack-list">{rows.map((row) => <li key={row.id} className="surface roomy">
        <div className="card-heading"><h2>{row.operator_name} · {rupees(row.amount_paise)}</h2><Status status={row.status} /></div>
        <p>Redeemable at request: {rupees(row.balance_at_request_paise)}</p>{row.reason && <p>{row.reason}</p>}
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
