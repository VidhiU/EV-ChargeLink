import Link from "next/link";
import { api, requireWorkspace } from "@/lib/api";
import { istDate, istTime, titleCase } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";
import { WorkspaceHeader } from "@/app/workspace-header";

export default async function AdminDashboard() {
  const { account, token } = await requireWorkspace("admin");
  const overview = await api<Schema["AdminOverview"]>("/api/v1/admin/overview", {}, token);
  const totals = [
    ["Operators", overview.operators], ["Stations", overview.stations], ["Chargers", overview.chargers],
    ["Drivers", overview.drivers], ["Awaiting review", overview.awaiting_review],
  ] as const;
  return (
    <>
      <WorkspaceHeader account={account} active="/admin" />
      <main className="flow-page standard-width">
        <div className="flow-heading"><h1>Platform Overview</h1><Link href="/admin/reviews" className="green-button">Review Queue</Link></div>
        <dl className="metrics">{totals.map(([label, count]) => <div className="surface roomy" key={label}><dt>{label}</dt><dd>{count}</dd></div>)}</dl>
        <section className="past-bookings"><h2>Recent Approval Decisions</h2>
          <ul className="stack-list">{overview.recent_decisions.map((decision, index) => (
            <li className="surface row-card" key={`${decision.created_at}-${index}`}>
              <div><h3>{decision.target}</h3><p className="muted">{decision.reason}</p>
                <p className="muted">{istDate(decision.created_at)} · {istTime(decision.created_at)} IST</p></div>
              <span className={`badge ${decision.decision === "approved" ? "green" : "subtle"}`}>{titleCase(decision.decision)}</span>
            </li>
          ))}</ul>
        </section>
      </main>
    </>
  );
}
