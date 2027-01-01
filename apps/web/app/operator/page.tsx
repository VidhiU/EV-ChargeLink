import Link from "next/link";
import { api, requireWorkspace } from "@/lib/api";
import { istDate, titleCase } from "@/lib/booking-ui";
import type { Schema, Station } from "@/lib/contracts";
import { WorkspaceHeader } from "@/app/workspace-header";
import { WorkflowForm } from "@/app/workflow-form";
import { discardStationDraft } from "@/app/booking-actions";
import { OperatorVerificationBanner } from "./verification-banner";

export default async function OperatorStations({ searchParams }: { searchParams: Promise<{ q?: string; status?: string }> }) {
  const { account, token } = await requireWorkspace("operator");
  const { q = "", status = "" } = await searchParams;
  const [stations, drafts, evidence] = await Promise.all([
    api<Station[]>("/api/v1/operator/stations", {}, token),
    api<Schema["DraftSummary"][]>("/api/v1/operator/station-drafts", {}, token),
    api<Schema["OperatorDocuments"]>("/api/v1/operator/documents", {}, token),
  ]);
  const matches = stations.filter((station) =>
    `${station.name} ${station.address}`.toLowerCase().includes(q.trim().toLowerCase()) &&
    (!status || (status === "pending"
      ? ["submitted", "under_review", "resubmitted"].includes(station.approval_status)
      : station.approval_status === "approved" && station.availability_status === status))
  );
  const matchingDrafts = !status || status === "draft" ? drafts.filter((draft) =>
    (draft.name || "Untitled station draft").toLowerCase().includes(q.trim().toLowerCase())) : [];
  return (
    <>
      <WorkspaceHeader account={account} active="/operator" />
      <main className="flow-page standard-width operator-stations">
        <div className="flow-heading">
          <div><h1>My Stations</h1><p className="muted">Manage charging locations, availability, and approval status.</p></div>
          <Link href="/operator/stations/new" className="green-button">+ Add New Station</Link>
        </div>
        {evidence.automatic_verification && <OperatorVerificationBanner evidence={evidence} hideWhenVerified
          pendingListing={stations.some((station) => station.verification_outcome === "pending")} />}
        <form className="inline-form operator-filter" aria-label="Search your stations">
          <input className="field" type="search" name="q" aria-label="Station name or area" placeholder="Search stations by name or area…" defaultValue={q} />
          <select className="field" name="status" aria-label="Station status" defaultValue={status}>
            <option value="">All stations</option><option value="draft">Drafts</option><option value="active">Active</option><option value="paused">Paused</option><option value="pending">Pending approval</option>
          </select>
          <button className="outline-button" type="submit">Apply filters</button>
        </form>
        <ul className="stack-list">
          {matchingDrafts.map((draft) => <li className="surface row-card" key={draft.id}>
            <div><h2>{draft.name || "Untitled station draft"} <span className="badge subtle">Draft</span></h2>
              <p className="muted">{draft.charger_count} {draft.charger_count === 1 ? "charger" : "chargers"} · Saved {istDate(draft.updated_at)}</p>
            </div>
            <div className="inline-form">
              <Link href={`/operator/stations/new?draft=${draft.id}`} className="green-button">Resume draft</Link>
              <details className="draft-discard"><summary>Discard</summary><WorkflowForm action={discardStationDraft}>
                <input type="hidden" name="draft_id" value={draft.id} /><input type="hidden" name="draft_version" value={draft.version} />
                <button className="outline-button" type="submit">Discard draft</button>
              </WorkflowForm></details>
            </div>
          </li>)}
          {matches.map((station) => <li className="surface row-card" key={station.id}>
            <div>
              <h2>{station.name} <span className="badge subtle">{station.station_type === "private" ? "Private Host" : "Authorized"}</span>
                <span className={`badge ${station.approval_status === "approved" ? "green" : "subtle"}`}>
                  {titleCase(station.approval_status === "approved" ? station.availability_status : station.approval_status)}
                </span>
                {station.approval_status === "approved" && <span className="badge green">{station.approval_actor === "ai" ? "AI verified" : "Admin verified"}</span>}
                {["submitted", "resubmitted", "under_review"].includes(station.approval_status) && station.verification_outcome && <span className="badge amber">{station.verification_outcome === "pending" ? "Verification in progress" : "Manual review required"}</span>}
              </h2>
              <p className="muted">{station.address}</p>
              <p className="muted">{station.chargers.length} {station.chargers.length === 1 ? "charger" : "chargers"}</p>
            </div>
            <Link href={`/operator/stations/${station.id}`} className="outline-button">View Details →</Link>
          </li>)}
        </ul>
        {!matches.length && !matchingDrafts.length && <p className="surface roomy muted">No stations match these filters.</p>}
      </main>
    </>
  );
}
