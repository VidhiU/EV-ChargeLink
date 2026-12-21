import Link from "next/link";
import { api, requireWorkspace } from "@/lib/api";
import { istDate, istTime, query, titleCase } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";
import { WorkspaceHeader } from "@/app/workspace-header";
import { WorkflowForm } from "@/app/workflow-form";
import { decideReview } from "@/app/booking-actions";
import { EvidenceDocuments } from "@/app/evidence-ui";
import { GalleryPreviews } from "@/app/gallery-photos";

export default async function ManualReviewQueue({ searchParams }: { searchParams: Promise<{ selected?: string; q?: string }> }) {
  const { account, token } = await requireWorkspace("admin");
  const { selected, q } = await searchParams;
  const reviews = await api<Schema["ReviewItem"][]>("/api/v1/admin/reviews", {}, token);
  const matches = reviews.filter((item) => !q || `${item.name} ${item.operator_name}`.toLowerCase().includes(q.trim().toLowerCase()));
  const item = matches.find((review) => review.id === selected) ?? matches[0];

  return (
    <>
      <WorkspaceHeader account={account} active="/admin/reviews" />
      <main className="flow-page standard-width">
        <div className="flow-heading">
          <div><h1>Manual Review Queue</h1><p className="muted">Review submitted stations, chargers, and changes.</p></div>
          <form className="inline-form"><input className="field" type="search" name="q" defaultValue={q} aria-label="Search submissions" placeholder="Search station or operator…" />
            <button className="outline-button" type="submit">Search</button></form>
        </div>
        <div className="review-tabs"><span>All Pending ({matches.length})</span></div>
        <div className="review-layout">
          <ul className="stack-list">
            {matches.map((review) => <li key={review.id}>
              <Link className="surface review-card" aria-current={item?.id === review.id ? "true" : undefined}
                href={`/admin/reviews${query({ q, selected: review.id })}`}>
                <span className="green-text small-label">{titleCase(review.target)} review</span>
                <strong>{review.name}</strong>
                <span className="muted">{review.operator_name}</span>
                <div className="card-heading"><span className="badge subtle">{titleCase(review.status)}</span>
                  <small>{istDate(review.submitted_at)} · {istTime(review.submitted_at)} IST</small></div>
              </Link>
            </li>)}
          </ul>
          {item ? <section className="surface roomy review-detail">
            <span className="badge green">{titleCase(item.target)} Review</span>
            <h2>{item.name}</h2><p className="muted">{item.operator_name} · {istDate(item.submitted_at)}</p>
            {item.verification_outcome && <div className="tinted-panel">
              <strong>Verification {item.verification_outcome}{item.confidence != null && ` · ${item.confidence}%`}</strong>
              <ul className="activity-list">{item.findings?.map((finding) => <li key={finding}>{finding}</li>)}</ul>
            </div>}
            <dl className="review-facts">
              {Object.entries(item.details).map(([label, detail]) => <div className="tinted-panel" key={label}>
                <dt>{label}</dt><dd>{detail}</dd>
              </div>)}
            </dl>
            {item.target === "station" && <section className="stack-list">
              <h3>Proposed driver gallery</h3>
              {item.photos?.length ? <>
                <p className="muted">Check the charging location and image content. Private-host photos must preserve the approximate address. Approved photos are visible to drivers.</p>
                <GalleryPreviews photos={item.photos} />
              </> : <p className="muted">No gallery photos in the proposed revision.</p>}
            </section>}
            <h3>Uploaded Verification Documents</h3>
            <EvidenceDocuments documents={item.documents ?? []} operatorDocuments={item.operator_documents ?? []}
              required={item.required_documents ?? []} checks={item.checks ?? []} />
            <WorkflowForm key={item.id} action={decideReview}>
              <input type="hidden" name="revision_id" value={item.id} />
              <input type="hidden" name="target" value={item.target} />
              <label className="field-label">Decision notes<textarea className="field" name="reason" rows={3} maxLength={500} placeholder="Required when rejecting a submission" /></label>
              <div className="inline-form">
                {item.status !== "under_review" && <button className="outline-button" type="submit" name="decision" value="start_review">Start review</button>}
                <button className="outline-button danger-button" type="submit" name="decision" value="reject">Reject</button>
                <button className="green-button" type="submit" name="decision" value="approve">Approve</button>
              </div>
            </WorkflowForm>
          </section> : <section className="surface roomy"><h2>No submissions to review</h2><p className="muted">New station and charger submissions will appear here.</p></section>}
        </div>
      </main>
    </>
  );
}
