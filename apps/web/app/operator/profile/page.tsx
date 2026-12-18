import Link from "next/link";
import { api, requireWorkspace } from "@/lib/api";
import type { Schema } from "@/lib/contracts";
import { OperationsPage } from "@/app/operations-ui";
import { saveOperatorProfile } from "@/app/operations-actions";
import { WorkflowForm } from "@/app/workflow-form";
import { PayoutDestinationField } from "../profile-fields";

export default async function OperatorProfilePage() {
  const { account, token } = await requireWorkspace("operator");
  const profile = await api<Schema["OperatorProfile"]>("/api/v1/operator/profile", {}, token);
  return <OperationsPage account={account} title="Operator profile">
    <Link className="outline-button" href="/operator/documents">Manage verification documents</Link>
    <section className="surface roomy">
      <WorkflowForm action={saveOperatorProfile}>
        <label className="field-label">Contact name<input className="field" name="display_name" defaultValue={profile.display_name} maxLength={120} required /></label>
        <label className="field-label">Business or host name<input className="field" name="company" defaultValue={profile.company} maxLength={120} required /></label>
        <label className="field-label">Operator type<input className="field" value={profile.operator_type === "authorized" ? "Authorized company" : "Private host"} readOnly /></label>
        <label className="field-label">Login email<input className="field" type="email" value={profile.email} readOnly /></label>
        <label className="field-label">Contact number<input className="field" type="tel" name="phone" defaultValue={profile.phone ?? ""} placeholder="+919000001001" /></label>
        <PayoutDestinationField value={profile.payout_destination} />
        <button className="green-button">Save profile</button>
      </WorkflowForm>
    </section>
  </OperationsPage>;
}
