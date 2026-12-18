import Link from "next/link";
import { requireWorkspace } from "@/lib/api";
import { submitStation } from "@/app/booking-actions";
import { WorkflowForm } from "@/app/workflow-form";
import { WorkspaceHeader } from "@/app/workspace-header";
import { ChargerFields, StationFields } from "../../listing-fields";

export default async function NewStation() {
  const { account } = await requireWorkspace("operator");
  const demo = process.env.SHOW_DEMO_ACCOUNTS === "true";
  return (
    <>
      <WorkspaceHeader account={account} minimal />
      <main className="flow-page setup-width">
        <Link className="breadcrumb" href="/operator">← My Stations</Link>
        <div className="flow-heading"><div><h1>Station &amp; First Charger Setup</h1>
          <p className="muted">Set the station details, amenities, and operating hours for your first charger.</p></div></div>
        <WorkflowForm action={submitStation} className="setup-form">
          <section className="surface roomy form-section">
            <h2><span className="badge green">1</span> Station Details</h2>
            <StationFields offerProof={demo} />
          </section>
          <section className="surface roomy form-section">
            <h2><span className="badge green">2</span> First Charger</h2>
            <ChargerFields offerProof={demo} />
          </section>
          <div className="form-submit">
            {demo && <p className="muted">Use synthetic files up to 2 MB each. Add your <Link href="/operator/documents">operator documents</Link> before submitting if you want automatic demo verification.</p>}
            <button className="green-button" type="submit">Submit for review →</button>
          </div>
        </WorkflowForm>
      </main>
    </>
  );
}
