import { displayCopy } from "@/lib/display-copy";
import Link from "next/link";
import { api, requireWorkspace } from "@/lib/api";
import { istDate, istTime, rupees, titleCase } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";
import { WorkspaceHeader } from "@/app/workspace-header";

function processingTime(seconds: number | null) {
  if (seconds == null) return "—";
  if (seconds >= 60) return `${(seconds / 60).toFixed(1)} min`;
  return `${seconds.toFixed(1)} s`;
}

export default async function AdminDashboard() {
  const { account, token } = await requireWorkspace("admin");
  const overview = await api<Schema["AdminOverview"]>("/api/v1/admin/overview", {}, token);
  const totals = [
    ["Operators", overview.operators], ["Stations", overview.stations], ["Chargers", overview.chargers],
    ["Drivers", overview.drivers], ["Bookings", overview.bookings], ["Awaiting review", overview.awaiting_review],
  ] as const;
  const money = [
    ["Held in escrow", overview.money.held_paise],
    ["Commission earned", overview.money.commission_paise],
    ["Refunds issued", overview.money.refunded_paise],
    ["Paid out to operators", overview.money.paid_out_paise],
  ] as const;
  const activity = [
    ["Today", overview.verification.today], ["Last 30 days", overview.verification.last_30_days],
  ] as const;
  return (
    <>
      <WorkspaceHeader account={account} active="/admin" />
      <main className="flow-page standard-width">
        <div className="flow-heading"><h1>Platform Overview</h1><Link href="/admin/reviews" className="green-button">Review Queue</Link></div>
        <dl className="metrics">{totals.map(([label, count]) => <div className="surface roomy" key={label}><dt>{label}</dt><dd>{count}</dd></div>)}</dl>
        <section className="past-bookings">
          <div className="flow-heading"><h2>Payment totals</h2><Link href="/admin/payments" className="outline-button">Payments &amp; escrow</Link></div>
          <dl className="metrics">{money.map(([label, amount]) => <div className="surface roomy" key={label}>
            <dt>{label}</dt><dd>{rupees(amount)}</dd>
          </div>)}</dl>
        </section>
        <section className="past-bookings">
          <div className="flow-heading"><h2>Verification activity</h2><Link href="/admin/verification" className="outline-button">Verification runs</Link></div>
          <div className="surface table-scroll"><table aria-label="Verification activity">
            <thead><tr><th scope="col">Period (IST)</th><th scope="col">Auto-approved</th><th scope="col">Auto-rejected</th>
              <th scope="col">Escalated to review</th><th scope="col">Errors or timeouts</th><th scope="col">Average time to result</th></tr></thead>
            <tbody>{activity.map(([period, counts]) => <tr key={period}>
              <th scope="row">{period}</th><td>{counts.auto_approved}</td><td>{counts.auto_rejected}</td>
              <td>{counts.escalated}</td><td>{counts.errors}</td><td>{processingTime(counts.average_seconds)}</td>
            </tr>)}</tbody>
          </table></div>
        </section>
        <section className="past-bookings">
          <h2>Recent verification errors</h2>
          {overview.verification.recent_errors.length ? <ul className="stack-list">{overview.verification.recent_errors.map((run) => (
            <li className="surface roomy" key={run.id}>
              <h3>{run.station_name} · {titleCase(run.target)} submission</h3>
              <p className="muted">{istDate(run.completed_at)} · {istTime(run.completed_at)} IST</p>
              <ul className="activity-list">{run.findings.map((finding, index) => <li key={index}>{displayCopy(finding)}</li>)}</ul>
            </li>
          ))}</ul> : <p className="surface roomy muted">No verification errors or timeouts recorded in the last 30 days.</p>}
        </section>
        <section className="past-bookings"><h2>Recent Approval Decisions</h2>
          <ul className="stack-list">{overview.recent_decisions.map((decision, index) => (
            <li className="surface row-card" key={`${decision.created_at}-${index}`}>
              <div><h3>{decision.target}</h3><p className="muted">{decision.reason ? displayCopy(decision.reason) : ""}</p>
                <p className="muted">{istDate(decision.created_at)} · {istTime(decision.created_at)} IST</p></div>
              <span className={`badge ${decision.decision === "approved" ? "green" : "subtle"}`}>{titleCase(decision.decision)}</span>
            </li>
          ))}</ul>
        </section>
      </main>
    </>
  );
}
