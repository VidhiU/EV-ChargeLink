import { requireWorkspace } from "@/lib/api";
import { WorkflowForm } from "@/app/workflow-form";
import { saveDriverProfile } from "@/app/booking-actions";
import { OnboardingShell } from "../onboarding-shell";

export default async function DriverProfile() {
  const { account } = await requireWorkspace("driver");
  return <OnboardingShell account={account} step={1}>
    <h1>Your profile</h1>
    <p className="muted">Set the name that appears on your charging bookings.</p>
    <WorkflowForm action={saveDriverProfile}>
      <label className="field-label">Name<input className="field" name="display_name" defaultValue={account.display_name} maxLength={120} required /></label>
      <button className="green-button" type="submit">Continue to vehicle details →</button>
    </WorkflowForm>
  </OnboardingShell>;
}
