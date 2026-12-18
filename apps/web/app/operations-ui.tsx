import Link from "next/link";
import { istDate, istTime, titleCase } from "@/lib/booking-ui";
import type { Identity, Role } from "@/lib/contracts";
import { adminTool, complaintTool, operatorTool } from "./operations-actions";
import { WorkflowForm } from "./workflow-form";
import { WorkspaceHeader } from "./workspace-header";

export function OperationsPage({ account, title, children }: {
  account: Identity; title: string; children: React.ReactNode;
}) {
  return <><WorkspaceHeader account={account} />
    <main className="flow-page standard-width">
      <div className="flow-heading"><h1>{title}</h1></div>
      <div className="stack-list">{children}</div>
    </main></>;
}

export function Empty({ children }: { children: React.ReactNode }) {
  return <p className="surface roomy muted">{children}</p>;
}

export function Status({ status }: { status: string }) {
  const green = ["paid", "released", "active", "resolved", "approved", "completed", "confirmed"].includes(status);
  return <span className={`badge ${green ? "green" : "subtle"}`}>{titleCase(status)}</span>;
}

export type Complaint = {
  id: string; booking_id: string; station_id: string; category: string; description: string; status: string;
  assigned_to: "operator" | "admin"; appeal_until: string | null; station_name: string;
  filename: string | null; driver_first_name: string; created_at: string;
  events: { action: string; remark: string | null; role: string; created_at: string }[];
};

export function ComplaintCards({ items, role }: { items: Complaint[]; role: Role }) {
  if (!items.length) return <Empty>No charging complaints yet.</Empty>;
  return <ul className="stack-list">
    {items.map((item) => <li key={item.id}><ComplaintCard item={item} role={role} /></li>)}
  </ul>;
}

export function ComplaintCard({ item, role, onBookingPage = false }: { item: Complaint; role: Role; onBookingPage?: boolean }) {
  const active = ["raised", "under_review"].includes(item.status);
  const openAppeal = item.status === "rejected" && item.assigned_to === "operator" &&
    Boolean(item.appeal_until && new Date(item.appeal_until).getTime() > Date.now());
  const decide = active && item.assigned_to === role;
  const review = item.status === "raised" && (role === "admin" || decide);
  return <article className="surface roomy">
    <div className="card-heading"><h2>{onBookingPage ? "Charging complaint" : item.station_name}</h2><Status status={item.status} /></div>
    <p className="muted">{titleCase(item.category)} · {istDate(item.created_at)}
      {role !== "driver" && ` · ${item.driver_first_name}`}</p>
    <p>{item.description}</p>
    {item.filename && <a className="outline-button" href={`/api/complaint-photo/${item.id}`}>Download attachment</a>}
    <ul className="activity-list">{item.events.map((event, i) => <li key={`${event.created_at}-${i}`}>
      <strong>{titleCase(event.action)}</strong> · {titleCase(event.role)} · {istDate(event.created_at)} · {istTime(event.created_at)} IST
      {event.remark && <p>{event.remark}</p>}
    </li>)}</ul>
    {role === "driver" && !onBookingPage && <Link className="breadcrumb" href={`/driver/bookings/${item.booking_id}`}>View booking</Link>}
    {role === "operator" && <Link className="breadcrumb" href={`/operator/bookings/${item.booking_id}`}>View booking</Link>}
    {role === "driver" && openAppeal && item.appeal_until && <p className="muted">
      Escalation deadline · {istDate(item.appeal_until)} · {istTime(item.appeal_until)} IST
    </p>}
    {(decide || review || (role === "driver" && (active || openAppeal))) && <WorkflowForm action={complaintTool}>
      <input type="hidden" name="role" value={role} /><input type="hidden" name="id" value={item.id} />
      <input type="hidden" name="booking_id" value={item.booking_id} />
      <input type="hidden" name="station_id" value={item.station_id} />
      {decide && <label className="field-label">Decision notes<textarea className="field" name="remark" maxLength={600} /></label>}
      <div className="inline-form">
        {review && <button className="outline-button" name="decision" value="review">Start review</button>}
        {decide && <><button className="outline-button" name="decision" value="reject">Reject</button>
          <button className="green-button" name="decision" value="resolve">Resolve and refund</button></>}
        {role === "driver" && <button className="outline-button" name="decision" value="withdraw">Withdraw complaint</button>}
        {role === "driver" && openAppeal && <button className="green-button" name="decision" value="escalate">Escalate to admin</button>}
      </div>
    </WorkflowForm>}
  </article>;
}

export type Appeal = {
  id: string; name: string; reason: string; appeal_id: string | null; appeal_status: string | null;
  current_status:string; appeal_reason: string | null; decision_reason: string | null;
};

export function AppealCards({ rows, admin }: { rows: Appeal[]; admin?: boolean }) {
  if (!rows.length) return <Empty>No listing appeals to show.</Empty>;
  return <ul className="stack-list">{rows.map((row) => <li className="surface roomy" key={row.id}>
    <div className="card-heading"><h2>{row.name}</h2><Status status={row.appeal_status ?? "rejected"} /></div>
    <p>{row.reason}</p>{row.appeal_reason && <p>Appeal: {row.appeal_reason}</p>}
    {row.decision_reason && <p>Decision: {row.decision_reason}</p>}
    {admin && row.appeal_status === "requested" && row.appeal_id && <WorkflowForm action={adminTool}>
      <input type="hidden" name="action" value="appeal" /><input type="hidden" name="id" value={row.appeal_id} />
      <label className="field-label">Final decision reason<input className="field" name="reason" required maxLength={600} /></label>
      <div className="inline-form"><button className="green-button" name="decision" value="approved">Approve appeal</button>
        <button className="outline-button" name="decision" value="rejected">Reject appeal</button></div>
    </WorkflowForm>}
    {!admin && !row.appeal_status && row.current_status === "rejected" && <WorkflowForm action={operatorTool}>
      <input type="hidden" name="action" value="appeal" /><input type="hidden" name="id" value={row.id} />
      <label className="field-label">Appeal reason<input className="field" name="reason" required maxLength={600} /></label>
      <button className="outline-button">Request manual review</button>
    </WorkflowForm>}
  </li>)}</ul>;
}
