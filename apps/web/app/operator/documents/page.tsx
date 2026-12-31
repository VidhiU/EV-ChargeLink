import Link from "next/link";
import { api, requireWorkspace } from "@/lib/api";
import type { Schema } from "@/lib/contracts";
import { Empty, OperationsPage } from "@/app/operations-ui";
import { documentLabel, ProfileDocumentResult } from "@/app/evidence-ui";
import { uploadOperatorDocument } from "@/app/booking-actions";
import { WorkflowForm } from "@/app/workflow-form";

export default async function OperatorDocumentsPage() {
  const { account, token } = await requireWorkspace("operator");
  const { policy, documents } = await api<Schema["OperatorDocuments"]>("/api/v1/operator/documents", {}, token);
  const demo = process.env.SHOW_DEMO_ACCOUNTS === "true";
  const current = documents.filter((document) => document.is_current);
  const history = documents.filter((document) => !document.is_current);
  const required = new Set(policy.required_documents);
  const uploaded = new Set(current.map((document) => document.document_type));
  const missing = policy.required_documents.filter((type) => !uploaded.has(type));

  return <OperationsPage account={account} active="/operator/documents" title="Verification documents">
    <section className="surface roomy stack-list">
      <div><p className="muted">These documents are captured when a station or charger is submitted for verification.</p>
        {demo && <p className="muted">Use synthetic samples up to 2 MB each. Admins can run an AI check on JPEG, PNG, WebP or PDFs up to five pages. To exercise the demo verifier, a text file can contain <code>CHARGELINK DEMO: PASS</code> or <code>CHARGELINK DEMO: FAIL</code>.</p>}</div>
      <div className="tinted-panel"><strong>{required.size - missing.length} of {required.size} required documents uploaded</strong>
        {missing.length > 0 && <p>{missing.map(documentLabel).join(", ")}</p>}</div>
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
          <label className="field-label">{document ? "Replace sample" : "Choose sample"}<input className="field" name="document" type="file" required /></label>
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
