import { displayCopy } from "@/lib/display-copy";
import Link from "next/link";
import { notFound } from "next/navigation";
import { EvidenceDocuments, TechnicalChecks } from "@/app/evidence-ui";
import { GalleryPreviews } from "@/app/gallery-photos";
import { adminTool } from "@/app/operations-actions";
import { OperationsPage } from "@/app/operations-ui";
import { WorkflowForm } from "@/app/workflow-form";
import { api, ApiError, requireWorkspace } from "@/lib/api";
import { istDate, istTime, query, titleCase } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";

export default async function VerificationSamplePage({ params }: { params: Promise<{ sampleId: string }> }) {
  const { account, token } = await requireWorkspace("admin");
  const { sampleId } = await params;
  let sample: Schema["VerificationSampleDetail"];
  try {
    sample = await api(`/api/v1/admin/verification/samples/${encodeURIComponent(sampleId)}`, {}, token);
  } catch (error) {
    if (error instanceof ApiError && (error.status === 404 || error.status === 422)) notFound();
    throw error;
  }

  return <OperationsPage account={account} active="/admin/verification" title="Sampled approval">
    <div className="inline-form">
      <Link className="breadcrumb" href={`/admin/verification/samples${sample.audit_outcome ? "?status=completed" : ""}`}>← Sampled approvals</Link>
      <Link className="outline-button" href={`/admin/audit${query({ target_id: sample.revision_id })}`}>View audit trail</Link>
    </div>
    <section className="surface roomy stack-list">
      <h2>{sample.name}</h2>
      <p>{sample.operator_name} · {titleCase(sample.target)} · Automatically approved {istDate(sample.completed_at)} {istTime(sample.completed_at)} IST</p>
      <p className="muted">{sample.confidence != null && `Confidence ${sample.confidence}% · `}{sample.risk && `${titleCase(sample.risk)} risk`}</p>
      {sample.findings.length > 0 && <ul className="activity-list">
        {sample.findings.map((finding, index) => <li key={index}>{displayCopy(finding)}</li>)}
      </ul>}
      <TechnicalChecks checks={sample.technical_checks} />
      {sample.photos.length > 0 && <section>
        <h3>Gallery at approval</h3>
        <GalleryPreviews photos={sample.photos} />
      </section>}
      <h3>Evidence at approval</h3>
      <EvidenceDocuments documents={sample.documents} operatorDocuments={sample.operator_documents}
        required={sample.required_documents} checks={sample.checks} />
    </section>
    {sample.audit_outcome ? <section className="surface roomy stack-list">
      <h2>{sample.audit_outcome === "revoked" ? "Approval revoked during audit" : "Audit completed"}</h2>
      <p>{sample.reviewer_name}{sample.reviewed_at && ` · ${istDate(sample.reviewed_at)} ${istTime(sample.reviewed_at)} IST`}</p>
      <p>{sample.audit_reason}</p>
    </section> : <section className="surface roomy stack-list">
      <h2>Record audit review</h2>
      <ReviewForm sampleId={sample.id} />
      {sample.can_revoke && <details className="edit-panel">
        <summary>Revoke approval</summary>
        <p className="muted">Revocation suspends the listing, cancels upcoming confirmed bookings, and issues refunds.</p>
        <ReviewForm sampleId={sample.id} revoke />
      </details>}
    </section>}
  </OperationsPage>;
}

function ReviewForm({ sampleId, revoke = false }: { sampleId: string; revoke?: boolean }) {
  return <WorkflowForm action={adminTool}>
    <input type="hidden" name="action" value="review-verification-sample" />
    <input type="hidden" name="id" value={sampleId} />
    <input type="hidden" name="decision" value={revoke ? "revoked" : "reviewed"} />
    <label className="field-label">{revoke ? "Reason for revoking approval" : "Audit notes"}
      <textarea className="field" name="reason" rows={3} maxLength={600} required />
    </label>
    <button className={revoke ? "outline-button danger-button" : "green-button"} type="submit">
      {revoke ? "Revoke approval and complete audit" : "Complete audit"}
    </button>
  </WorkflowForm>;
}
