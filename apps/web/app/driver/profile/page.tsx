import { api, requireWorkspace } from "@/lib/api";
import type { Schema } from "@/lib/contracts";
import { OperationsPage } from "@/app/operations-ui";
import { WorkflowForm } from "@/app/workflow-form";
import { saveDriverProfile } from "@/app/booking-actions";
import { OnboardingShell } from "../onboarding-shell";

export default async function DriverProfile() {
  const { account, token } = await requireWorkspace("driver");
  const [profile, vehicles] = await Promise.all([
    api<Schema["DriverProfile"]>("/api/v1/driver/profile", {}, token),
    api<Schema["VehicleSummary"][]>("/api/v1/driver/vehicles", {}, token),
  ]);
  const onboarding = vehicles.length === 0;
  const fields = <>
    <p className="muted">Manage the contact information associated with your account.</p>
    <WorkflowForm action={saveDriverProfile}>
      <label className="field-label">Name<input className="field" name="display_name" defaultValue={profile.display_name} maxLength={120} required /></label>
      <label className="field-label">Verified phone<input className="field" type="tel" value={profile.phone} readOnly /></label>
      <label className="field-label">Email<input className="field" name="email" type="email" defaultValue={profile.email ?? ""}
        maxLength={254} placeholder="you@example.test" /></label>
      <button className="green-button" type="submit">{onboarding ? "Continue to vehicle details →" : "Save profile"}</button>
    </WorkflowForm>
  </>;
  return onboarding ? <OnboardingShell account={account} step={1}><h1>Your profile</h1>{fields}</OnboardingShell>
    : <OperationsPage account={account} title="Your profile"><section className="surface roomy">{fields}</section></OperationsPage>;
}
