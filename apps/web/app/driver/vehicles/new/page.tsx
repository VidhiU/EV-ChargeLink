import { requireWorkspace } from "@/lib/api";
import { connectors } from "@/lib/booking-ui";
import { WorkflowForm } from "@/app/workflow-form";
import { addVehicle } from "@/app/booking-actions";
import { OnboardingShell } from "../../onboarding-shell";

export default async function AddVehiclePage() {
  const { account } = await requireWorkspace("driver");
  return <OnboardingShell account={account} step={2}>
    <h1>Add your EV</h1>
    <p className="muted">We use your vehicle’s connector type to find compatible charging stations.</p>
    <WorkflowForm action={addVehicle}>
      <div className="form-grid">
        <label className="field-label">Make<input className="field" name="make" maxLength={80} required /></label>
        <label className="field-label">Model<input className="field" name="model" maxLength={80} required /></label>
        <label className="field-label">Registration Number<input className="field" name="registration_number" minLength={3} maxLength={32} required /></label>
        <label className="field-label">Battery Capacity (kWh)<input className="field" name="battery_kwh" type="number" min=".01" max="99999.99" step=".01" required /></label>
      </div>
      <fieldset className="form-fields"><legend className="field-label">Connector Type</legend>
        <div className="choice-grid">
          {connectors.map((connector, index) => <label key={connector}><input type="radio" name="connector_type"
            value={connector} defaultChecked={index === 0} required />{connector}</label>)}
        </div>
      </fieldset>
      <div className="form-grid">
        <label className="field-label">Maximum AC Rate (kW)<input className="field" name="max_ac_kw" type="number" min=".01" max="99999.99" step=".01" /></label>
        <label className="field-label">Maximum DC Rate (kW)<input className="field" name="max_dc_kw" type="number" min=".01" max="99999.99" step=".01" /></label>
      </div>
      <label className="checkbox-label tinted-panel"><input type="checkbox" name="is_default" /> Set as default vehicle</label>
      <div className="form-submit"><button className="green-button" type="submit">Continue to location →</button></div>
    </WorkflowForm>
  </OnboardingShell>;
}
