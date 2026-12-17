import { notFound } from "next/navigation";
import { api, ApiError, requireWorkspace } from "@/lib/api";
import { istDate } from "@/lib/booking-ui";
import { adminTool } from "@/app/operations-actions";
import { Empty, OperationsPage, Status } from "@/app/operations-ui";
import { WorkflowForm } from "@/app/workflow-form";

type AccountDetails = {
  display_name: string; company: string | null; email: string | null; phone: string | null;
  created_at: string; role: "driver" | "operator";
  stations?: {id:string;name:string;approval_status:string;availability_status:string;
    published_revision_id:string|null;charger_approvals:string[]}[];
  vehicles?: {make:string;model:string;registration_number:string;connector_type:string;archived_at:string|null}[];
  bookings?: {id:string;starts_at:string;status:string;snapshot:{station_name:string}}[];
};

export default async function AccountDetailsPage({ params }: { params: Promise<{accountId:string}> }) {
  const { account, token } = await requireWorkspace("admin");
  const { accountId } = await params;
  let details: AccountDetails;
  try {
    details = await api(`/api/v1/admin/accounts/${accountId}`, {}, token);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) notFound();
    throw error;
  }
  return <OperationsPage account={account} title={details.company || details.display_name}>
    <section className="surface roomy"><p>{details.display_name}</p><p>{details.email || details.phone}</p><p>Joined {istDate(details.created_at)}</p></section>
    {details.role === "driver" ? <section className="surface roomy"><h2>Vehicles</h2>
      {!details.vehicles?.length && <Empty>No vehicles.</Empty>}
      <ul className="activity-list">{details.vehicles?.map((vehicle, index) => <li key={index}>
        {vehicle.make} {vehicle.model} · {vehicle.registration_number} · {vehicle.connector_type}
        {vehicle.archived_at && " · Archived"}</li>)}</ul>
      <h2>Bookings</h2><ul className="activity-list">{details.bookings?.map((booking) => <li key={booking.id}>
        {booking.snapshot.station_name} · {istDate(booking.starts_at)} <Status status={booking.status} /></li>)}</ul>
    </section> : <ul className="stack-list">{details.stations?.map((station) => <li className="surface roomy" key={station.id}>
      <div className="card-heading"><h2>{station.name}</h2><Status status={station.availability_status} /></div>
      <p>Approval <Status status={station.approval_status} /></p>
      {station.availability_status !== "closed" && <WorkflowForm action={adminTool}>
        <input type="hidden" name="action" value="govern" /><input type="hidden" name="id" value={station.id} />
        <label className="field-label">Reason<input className="field" name="reason" required maxLength={600} /></label>
        <div className="inline-form">
          {station.availability_status === "suspended" ? <button className="green-button" name="decision" value="reactivate">Reactivate</button>
            : <button className="outline-button" name="decision" value="suspend">Suspend station</button>}
          <button className="outline-button danger-button" name="decision" value="close">Close permanently</button>
        </div>
      </WorkflowForm>}
      {station.availability_status !== "closed" && (station.published_revision_id || station.charger_approvals.length > 0) &&
        <details className="edit-panel"><summary>Revoke an approval</summary>
          {station.published_revision_id && <WorkflowForm action={adminTool}>
            <input type="hidden" name="action" value="revoke" /><input type="hidden" name="target" value="station" />
            <input type="hidden" name="id" value={station.published_revision_id} />
            <label className="field-label">Station revocation reason<input className="field" name="reason" required maxLength={600} /></label>
            <button className="outline-button danger-button">Revoke station approval</button>
          </WorkflowForm>}
          {station.charger_approvals.length > 0 && <WorkflowForm action={adminTool}>
            <input type="hidden" name="action" value="revoke" /><input type="hidden" name="target" value="charger" />
            <label className="field-label">Charger approval<select name="id" className="field">{station.charger_approvals.map((id) =>
              <option value={id} key={id}>{id}</option>)}</select></label>
            <label className="field-label">Charger revocation reason<input className="field" name="reason" required maxLength={600} /></label>
            <button className="outline-button danger-button">Revoke charger approval</button>
          </WorkflowForm>}
        </details>}
    </li>)}</ul>}
  </OperationsPage>;
}
