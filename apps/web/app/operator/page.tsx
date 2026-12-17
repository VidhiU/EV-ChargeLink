import Link from "next/link";
import { api, requireWorkspace } from "@/lib/api";
import { titleCase } from "@/lib/booking-ui";
import type { Station } from "@/lib/contracts";
import { WorkspaceHeader } from "@/app/workspace-header";

export default async function OperatorStations({ searchParams }: { searchParams: Promise<{ q?: string; status?: string }> }) {
  const { account, token } = await requireWorkspace("operator");
  const { q = "", status = "" } = await searchParams;
  const stations = await api<Station[]>("/api/v1/operator/stations", {}, token);
  const matches = stations.filter((station) =>
    `${station.name} ${station.address}`.toLowerCase().includes(q.trim().toLowerCase()) &&
    (!status || (status === "pending"
      ? ["submitted", "under_review", "resubmitted"].includes(station.approval_status)
      : station.approval_status === "approved" && station.availability_status === status))
  );
  return (
    <>
      <WorkspaceHeader account={account} active="/operator" />
      <main className="flow-page standard-width operator-stations">
        <div className="flow-heading">
          <div><h1>My Stations</h1><p className="muted">Manage charging locations, availability, and approval status.</p></div>
          <Link href="/operator/stations/new" className="green-button">+ Add New Station</Link>
        </div>
        <form className="inline-form operator-filter" aria-label="Search your stations">
          <input className="field" type="search" name="q" aria-label="Station name or area" placeholder="Search stations by name or area…" defaultValue={q} />
          <select className="field" name="status" aria-label="Station status" defaultValue={status}>
            <option value="">All stations</option><option value="active">Active</option><option value="paused">Paused</option><option value="pending">Pending approval</option>
          </select>
          <button className="outline-button" type="submit">Apply filters</button>
        </form>
        <ul className="stack-list">
          {matches.map((station) => <li className="surface row-card" key={station.id}>
            <div>
              <h2>{station.name} <span className="badge subtle">{station.station_type === "private" ? "Private Host" : "Authorized"}</span>
                <span className={`badge ${station.approval_status === "approved" ? "green" : "subtle"}`}>
                  {titleCase(station.approval_status === "approved" ? station.availability_status : station.approval_status)}
                </span>
              </h2>
              <p className="muted">{station.address}</p>
              <p className="muted">{station.chargers.length} {station.chargers.length === 1 ? "charger" : "chargers"}</p>
            </div>
            <Link href={`/operator/stations/${station.id}`} className="outline-button">View Details →</Link>
          </li>)}
        </ul>
        {!matches.length && <p className="surface roomy muted">No stations match these filters.</p>}
      </main>
    </>
  );
}
