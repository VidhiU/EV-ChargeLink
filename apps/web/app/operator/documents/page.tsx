import Link from "next/link";
import { api, requireWorkspace } from "@/lib/api";
import type { Schema } from "@/lib/contracts";
import { Empty, OperationsPage } from "@/app/operations-ui";
import { documentLabel, ProfileDocumentResult } from "@/app/evidence-ui";
import { uploadOperatorDocument } from "@/app/booking-actions";
import { WorkflowForm } from "@/app/workflow-form";
import { OperatorVerificationBanner } from "../verification-banner";

export default async function OperatorDocumentsPage() {
  const { account, token } = await requireWorkspace("operator");
  const evidence = await api<Schema["OperatorDocuments"]>("/api/v1/operator/documents", {}, token);
  const { policy, documents } = evidence;
  const demo = process.env.SHOW_DEMO_ACCOUNTS === "true";
  const current = documents.filter((document) => document.is_current);
  const history = documents.filter((document) => !document.is_current);
  const required = new Set(policy.required_documents);
  return <OperationsPage account={account} active="/operator/documents" title="Verification documents">
    {evidence.automatic_verification && <OperatorVerificationBanner evidence={evidence} />}
    <section className="surface roomy stack-list">
      <div><p className="muted">Required operator credentials are checked automatically and reused for new listings. A changed document or operator identity needs a new check.</p>
        {demo && <p className="muted">Accepted formats: JPEG, PNG, WebP or PDF (up to five pages). Maximum 2 MB per file.</p>}</div>
      <Link className="outline-button" href="/operator/stations/new">Add a charging station</Link>
    </section>
    {policy.allowed_documents.map((type) => {
      const document = current.find((row) => row.document_type === type);
      return <section className="surface roomy stack-list" key={type} id={`document-${type}`}>
        {document ? <ProfileDocumentResult document={document} /> : <div className="card-heading">
          <h2>{documentLabel(type)}</h2><span className="badge subtle">{required.has(type) ? "Required" : "Optional"}</span>
        </div>}
        {demo && <WorkflowForm action={uploadOperatorDocument} key={document?.id ?? type}>
          <input type="hidden" name="document_type" value={type} />
          <label className="field-label">{document ? "Replace document" : "Choose document"}<input className="field" name="document" type="file"
            accept="image/jpeg,image/png,image/webp,application/pdf" title="Choose a JPEG, PNG, WebP or PDF document." required /></label>
          {evidence.automatic_verification && required.has(type) && <label className="checkbox-label">
            <input type="checkbox" name="synthetic_confirmed" required /> I confirm this is a sample document and authorize automated verification.
          </label>}
          <button className="green-button">{document ? "Upload new version" : "Upload document"}</button>
        </WorkflowForm>}
      </section>;
    })}
    <section className="stack-list"><h2>Previous document versions</h2>
      {history.length ? <ul className="stack-list">{history.map((document) => <li className="surface roomy" key={document.id}>
        <ProfileDocumentResult document={document} />
      </li>)}</ul> : <Empty>No previous versions.</Empty>}
    </section>
  </OperationsPage>;
}
