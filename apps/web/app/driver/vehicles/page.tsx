import Link from "next/link";
import { api, requireWorkspace } from "@/lib/api";
import type { Vehicle } from "@/lib/contracts";
import { WorkspaceHeader } from "@/app/workspace-header";
import { driverTool } from "@/app/operations-actions";
import { WorkflowForm } from "@/app/workflow-form";
import { connectors } from "@/lib/booking-ui";

export default async function VehiclesPage() {
  const { account, token } = await requireWorkspace("driver");
  const vehicles = await api<Vehicle[]>("/api/v1/driver/vehicles", {}, token);
  return (
    <>
      <WorkspaceHeader account={account} active="/driver/vehicles" />
      <main className="flow-page standard-width">
        <div className="flow-heading">
          <div><h1>My Vehicles</h1><p className="muted">Choose a vehicle to find compatible chargers.</p></div>
          <Link className="green-button" href="/driver/vehicles/new">Add vehicle</Link>
        </div>
        <ul className="stack-list">
          {vehicles.map((vehicle) => <li className="surface row-card" key={vehicle.id}>
            <div>
              <h2>{vehicle.make} {vehicle.model} {vehicle.is_default && <span className="badge green">Default</span>}</h2>
              <p className="muted">{vehicle.registration_number} · {vehicle.connector_type} · {Number(vehicle.battery_kwh)} kWh</p>
            </div>
            <div className="inline-form"><Link className="outline-button" href={`/driver?vehicle=${vehicle.id}`}>Find stations</Link></div>
            <details className="edit-panel" style={{ width: "100%" }}><summary>Manage vehicle</summary>
              <WorkflowForm action={driverTool}>
                <input type="hidden" name="id" value={vehicle.id} /><input type="hidden" name="action" value="edit-vehicle" />
                <div className="form-grid">
                  <label className="field-label">Make<input className="field" name="make" defaultValue={vehicle.make} maxLength={80} required /></label>
                  <label className="field-label">Model<input className="field" name="model" defaultValue={vehicle.model} maxLength={80} required /></label>
                  <label className="field-label">Registration<input className="field" name="registration" defaultValue={vehicle.registration_number} minLength={3} maxLength={32} required /></label>
                  <label className="field-label">Connector<select className="field" name="connector" defaultValue={vehicle.connector_type}>
                    {connectors.map((connector) => <option key={connector}>{connector}</option>)}</select></label>
                  <label className="field-label">Battery (kWh)<input className="field" name="battery" type="number" step=".01" min=".01" max="99999.99" defaultValue={vehicle.battery_kwh} required /></label>
                  <label className="field-label">AC maximum (kW)<input className="field" name="max_ac" type="number" step=".01" min=".01" max="99999.99" defaultValue={vehicle.max_ac_kw ?? ""} /></label>
                  <label className="field-label">DC maximum (kW)<input className="field" name="max_dc" type="number" step=".01" min=".01" max="99999.99" defaultValue={vehicle.max_dc_kw ?? ""} /></label>
                </div>
                <label><input name="is_default" type="checkbox" defaultChecked={vehicle.is_default} /> Set as default</label>
                <button className="green-button">Save vehicle</button>
              </WorkflowForm>
              <WorkflowForm action={driverTool}><input type="hidden" name="id" value={vehicle.id} />
                <input type="hidden" name="action" value="archive-vehicle" />
                <button className="outline-button danger-button">Remove vehicle from profile</button></WorkflowForm>
            </details>
          </li>)}
        </ul>
        {!vehicles.length && <p className="muted">You haven’t added a vehicle yet.</p>}
      </main>
    </>
  );
}
