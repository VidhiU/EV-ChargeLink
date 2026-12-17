import Link from "next/link";
import { notFound } from "next/navigation";
import { api, requireWorkspace } from "@/lib/api";
import { istDay, istRange, rupees, titleCase } from "@/lib/booking-ui";
import type { Schema, Station } from "@/lib/contracts";
import { submitListingChange } from "@/app/booking-actions";
import { WorkflowForm } from "@/app/workflow-form";
import { WorkspaceHeader } from "@/app/workspace-header";
import { operatorTool } from "@/app/operations-actions";
import { ChargerFields, StationFields } from "../../listing-fields";

const awaiting = new Set(["submitted", "under_review", "resubmitted"]);

export default async function OperatorStationDetails({ params, searchParams }: {
  params: Promise<{ stationId: string }>;
  searchParams: Promise<{ day?: string }>;
}) {
  const { account, token } = await requireWorkspace("operator");
  const { stationId } = await params;
  const { day } = await searchParams;
  const date = day && /^\d{4}-\d{2}-\d{2}$/.test(day) ? day : istDay();
  const stations = await api<Station[]>("/api/v1/operator/stations", {}, token);
  const station = stations.find((item) => item.id === stationId);
  if (!station) notFound();
  const availability = await api<Record<string, Schema["SlotView"][]>>(`/api/v1/operator/stations/${stationId}/availability?day=${date}`, {}, token);
  const demo = process.env.SHOW_DEMO_ACCOUNTS === "true";
  const target = <input type="hidden" name="station_id" value={stationId} />;
  return (
    <>
      <WorkspaceHeader account={account} active="/operator" />
      <main className="flow-page standard-width">
        <Link className="breadcrumb" href="/operator">← My Stations</Link>
        <div className="flow-heading"><div><h1>{station.name}</h1><p className="muted">{station.address}</p></div>
          <div className="inline-form"><span className="badge green">{titleCase(station.approval_status)}</span>
            <Link className="outline-button" href={`/operator/bookings?station_id=${station.id}`}>View session history</Link>
          </div></div>
        <div className="stack-list">
          {["active", "paused"].includes(station.availability_status) && <WorkflowForm action={operatorTool}>
            <input type="hidden" name="id" value={station.id} /><input type="hidden" name="action" value="station-state" />
            <input type="hidden" name="status" value={station.availability_status === "active" ? "paused" : "active"} />
            <button className="outline-button">{station.availability_status === "active" ? "Pause station" : "Resume station"}</button>
          </WorkflowForm>}
          {station.approval_status === "rejected" && <p className="surface roomy form-error">{station.approval_reason}</p>}
          {!awaiting.has(station.approval_status) && <details className="surface roomy edit-panel">
            <summary>{station.approval_status === "rejected" ? "Revise and resubmit station" : "Submit station changes"}</summary>
            <WorkflowForm action={submitListingChange}>{target}<input type="hidden" name="kind" value="station" />
              <StationFields station={station} offerProof={demo} />
              <button className="green-button" type="submit">Submit station for review</button>
            </WorkflowForm>
          </details>}
          <section className="surface roomy">
            <div className="flow-heading"><h2>Availability timeline</h2>
              <form className="inline-form"><label htmlFor="timeline-day">Date (IST)</label><input id="timeline-day" className="field" type="date" name="day" defaultValue={date} required />
                <button className="outline-button" type="submit">Show day</button></form>
            </div>
            <ul className="stack-list">
              {station.chargers.map((charger) => <li className="operator-bay" key={charger.id}>
                <div className="card-heading"><h3>{charger.connector_type} · {charger.charger_type} · {Number(charger.power_kw)} kW</h3>
                  <span className={`badge ${charger.approval_status === "approved" ? "green" : "subtle"}`}>{titleCase(charger.approval_status)}</span></div>
                <p className="muted">{rupees(charger.price_per_hour_paise)} per hour</p>
                {charger.approval_status === "rejected" && <p className="form-error">{charger.approval_reason}</p>}
                <ul className="timeline">
                  {(availability[charger.id] ?? []).map((slot) => <li className={`tile-${slot.status}`} key={slot.starts_at}>
                    {istRange(slot.starts_at, slot.ends_at)}<strong>{titleCase(slot.status)}</strong>
                  </li>)}
                </ul>
                {!availability[charger.id]?.length && <p className="muted">No approved operating hours for this day.</p>}
                {["active", "paused"].includes(charger.availability_status) && <WorkflowForm action={operatorTool}>
                  <input type="hidden" name="id" value={charger.id} /><input type="hidden" name="action" value="charger-state" />
                  <input type="hidden" name="status" value={charger.availability_status === "active" ? "paused" : "active"} />
                  <button className="outline-button">{charger.availability_status === "active" ? "Pause charger" : "Resume charger"}</button>
                </WorkflowForm>}
                {!awaiting.has(charger.approval_status) && <details className="edit-panel">
                  <summary>{charger.approval_status === "rejected" ? "Revise and resubmit charger" : "Submit charger changes"}</summary>
                  <WorkflowForm action={submitListingChange}>{target}<input type="hidden" name="kind" value="charger" />
                    <input type="hidden" name="charger_id" value={charger.id} /><ChargerFields charger={charger} offerProof={demo} />
                    <button className="green-button" type="submit">Submit charger for review</button>
                  </WorkflowForm>
                </details>}
              </li>)}
            </ul>
          </section>
          <details className="surface roomy edit-panel"><summary>Add another charger</summary>
            <WorkflowForm action={submitListingChange}>{target}<input type="hidden" name="kind" value="charger" />
              <ChargerFields offerProof={demo} /><button className="green-button" type="submit">Submit charger for review</button>
            </WorkflowForm>
          </details>
        </div>
      </main>
    </>
  );
}
