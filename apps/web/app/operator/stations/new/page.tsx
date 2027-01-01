import Link from "next/link";
import { notFound } from "next/navigation";
import { api, ApiError, requireWorkspace } from "@/lib/api";
import type { Schema } from "@/lib/contracts";
import { istDate, istTime } from "@/lib/booking-ui";
import { submitStation } from "@/app/booking-actions";
import { WorkflowForm } from "@/app/workflow-form";
import { WorkspaceHeader } from "@/app/workspace-header";
import { StationFields } from "../../listing-fields";
import { ChargerBatchFields } from "../../charger-batch-fields";
import { OperatorVerificationBanner, requiredCredentials } from "../../verification-banner";

export default async function NewStation({ searchParams }: { searchParams: Promise<{ draft?: string }> }) {
  const { account, token } = await requireWorkspace("operator");
  const { draft: draftId } = await searchParams;
  let draft: Schema["DraftView"] | undefined;
  if (draftId) {
    try {
      draft = await api<Schema["DraftView"]>(`/api/v1/operator/station-drafts/${encodeURIComponent(draftId)}`, {}, token);
    } catch (error) {
      if (error instanceof ApiError && [404, 422].includes(error.status)) notFound();
      throw error;
    }
  }
  const demo = process.env.SHOW_DEMO_ACCOUNTS === "true";
  const evidence = await api<Schema["OperatorDocuments"]>("/api/v1/operator/documents", {}, token);
  const missing = evidence.automatic_verification && requiredCredentials(evidence).some(({document}) => !document || document.ai_status === "consent_required");
  return (
    <>
      <WorkspaceHeader account={account} minimal />
      <main className="flow-page setup-width">
        <Link className="breadcrumb" href="/operator">← My Stations</Link>
        <div className="flow-heading"><div><h1>{draft ? "Resume station draft" : "Station & Charger Setup"}</h1>
          <p className="muted">{draft ? `Draft saved ${istDate(draft.updated_at)} · ${istTime(draft.updated_at)} IST`
            : "Set up the station and the individual chargers you want to submit for review."}</p></div></div>
        {evidence.automatic_verification && <OperatorVerificationBanner evidence={evidence} />}
        <WorkflowForm action={submitStation} className="setup-form" key={draft ? `${draft.id}-${draft.version}` : "new"}>
          {draft && <><input type="hidden" name="draft_id" value={draft.id} /><input type="hidden" name="draft_version" value={draft.version} /></>}
          <section className="surface roomy form-section">
            <h2><span className="badge green">1</span> Station Details</h2>
            <StationFields offerProof={demo} draft={draft?.station} />
          </section>
          <section className="surface roomy form-section">
            <h2><span className="badge green">2</span> Chargers</h2>
            <ChargerBatchFields offerProof={demo} drafts={draft?.chargers} />
          </section>
          <div className="form-submit">
            <p className="muted">Use files up to 2 MB each and 8 MB total, including gallery photos.
              {demo && <> Complete your <Link href="/operator/documents">operator verification documents</Link> before submitting.</>}</p>
            <div className="inline-form">
              <button className="green-button" type="submit" name="intent" value="submit" disabled={missing}>Submit for verification →</button>
              <button className="outline-button" type="submit" name="intent" value="draft" formNoValidate>Save draft</button>
            </div>
          </div>
        </WorkflowForm>
      </main>
    </>
  );
}
