import { displayCopy } from "@/lib/display-copy";
import Link from "next/link";
import { notFound } from "next/navigation";
import { EvidenceDocuments, TechnicalChecks } from "@/app/evidence-ui";
import { GalleryPreviews } from "@/app/gallery-photos";
import { adminTool } from "@/app/operations-actions";
import { OperationsPage, Status } from "@/app/operations-ui";
import { WorkflowForm } from "@/app/workflow-form";
import { api, ApiError, requireWorkspace } from "@/lib/api";
import { istDate, istTime, query, titleCase } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";

export default async function ReviewAppealPage({ params }: { params: Promise<{ appealId: string }> }) {
  const { account, token } = await requireWorkspace("admin");
  const { appealId } = await params;
  let appeal: Schema["AppealReviewDetail"];
  try {
    appeal = await api(`/api/v1/admin/appeals/${encodeURIComponent(appealId)}`, {}, token);
  } catch (error) {
    if (error instanceof ApiError && (error.status === 404 || error.status === 422)) notFound();
    throw error;
  }

  return <OperationsPage account={account} active="/admin/appeals" title="Listing appeal">
    <div className="inline-form">
      <Link className="breadcrumb" href="/admin/reviews?view=appeals">← Appeal queue</Link>
      <Link className="outline-button" href={`/admin/audit${query({ target_id: appeal.id })}`}>Appeal audit trail</Link>
      <Link className="outline-button" href={`/admin/audit${query({ target_id: appeal.revision_id })}`}>Listing audit trail</Link>
    </div>
    <section className="surface roomy stack-list">
      <div className="card-heading"><h2>{appeal.name}</h2>
        <Status status={appeal.status === "requested" ? "awaiting review" : appeal.status} />
      </div>
      <p className="muted">{appeal.operator_name} · {titleCase(appeal.target)}</p>
      <section className="stack-list">
        <h3>Original rejection</h3>
        <p>{appeal.rejection_reason}</p>
        <p className="muted">{appeal.rejector_name ?? (appeal.rejection_source === "ai" ? "AI verifier" : "Admin")} ·{" "}
          <time dateTime={appeal.rejected_at}>{istDate(appeal.rejected_at)} {istTime(appeal.rejected_at)} IST</time>
        </p>
      </section>
      <section className="stack-list">
        <h3>Operator’s appeal</h3>
        <p>{appeal.appeal_reason}</p>
        <p className="muted">Requested <time dateTime={appeal.requested_at}>{istDate(appeal.requested_at)} {istTime(appeal.requested_at)} IST</time></p>
      </section>
    </section>
    <section className="surface roomy stack-list">
      <h2>Rejected revision</h2>
      <dl className="review-facts">
        {Object.entries(appeal.details).map(([label, value]) => <div className="tinted-panel" key={label}>
          <dt>{label}</dt><dd>{value}</dd>
        </div>)}
      </dl>
      {appeal.verification_outcome && <div className="tinted-panel stack-list">
        <div className="card-heading"><strong>Original verification</strong><Status status={appeal.verification_outcome} /></div>
        <p className="muted">{appeal.confidence != null && `Confidence ${appeal.confidence}% · `}
          {appeal.risk && `${titleCase(appeal.risk)} risk`}</p>
        {appeal.findings.length > 0 && <ul className="activity-list">
          {appeal.findings.map((finding, index) => <li key={index}>{displayCopy(finding)}</li>)}
        </ul>}
      </div>}
      <TechnicalChecks checks={appeal.technical_checks} />
      {appeal.photos.length > 0 && <section className="stack-list">
        <h3>Gallery photos on this revision</h3>
        <GalleryPreviews photos={appeal.photos} />
      </section>}
      <h3>Evidence captured at submission</h3>
      <EvidenceDocuments documents={appeal.documents} operatorDocuments={appeal.operator_documents}
        required={appeal.required_documents} checks={appeal.checks} />
    </section>
    <section className="surface roomy stack-list">
      <h2>Final decision</h2>
      {appeal.status === "requested" ? <WorkflowForm action={adminTool}>
        <input type="hidden" name="action" value="appeal" />
        <input type="hidden" name="id" value={appeal.id} />
        <label className="field-label">Decision reason
          <textarea className="field" name="reason" required maxLength={600} rows={3} />
        </label>
        <div className="inline-form">
          <button className="green-button" type="submit" name="decision" value="approved">Approve appeal</button>
          <button className="outline-button danger-button" type="submit" name="decision" value="rejected">Reject appeal</button>
        </div>
      </WorkflowForm> : <>
        <p>{appeal.decision_reason}</p>
        <p className="muted">{appeal.reviewer_name ?? "Admin"}{appeal.decided_at && ` · ${istDate(appeal.decided_at)} ${istTime(appeal.decided_at)} IST`}</p>
      </>}
    </section>
  </OperationsPage>;
}
