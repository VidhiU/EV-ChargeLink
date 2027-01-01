import { displayCopy } from "@/lib/display-copy";
import Link from "next/link";
import { api, ApiError, requireWorkspace } from "@/lib/api";
import { istDate, istTime, query, titleCase } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";
import { WorkspaceHeader } from "@/app/workspace-header";
import { WorkflowForm } from "@/app/workflow-form";
import { decideReview } from "@/app/booking-actions";
import { EvidenceDocuments, TechnicalChecks } from "@/app/evidence-ui";
import { GalleryPreviews } from "@/app/gallery-photos";
import { searchValue, type HistorySearch } from "@/app/booking-history-filters";
import { Empty } from "@/app/operations-ui";
import { DocumentAIReview } from "./document-ai-review";

const path = "/admin/reviews";

export default async function ManualReviewQueue({ searchParams }: { searchParams: Promise<HistorySearch> }) {
  const { account, token } = await requireWorkspace("admin");
  const search = await searchParams;
  const appeals = searchValue(search.view) === "appeals";
  const q = searchValue(search.q);

  return (
    <>
      <WorkspaceHeader account={account} active="/admin/reviews" />
      <main className="flow-page standard-width">
        <div className="flow-heading">
          <h1>Manual Review Queue</h1>
          <form action={path} className="inline-form">
            {appeals && <input type="hidden" name="view" value="appeals" />}
            <input className="field" type="search" name="q" defaultValue={q} maxLength={120}
              aria-label={appeals ? "Search appeals" : "Search submissions"} placeholder="Search listing or operator…" />
            <button className="outline-button" type="submit">Search</button></form>
        </div>
        <nav className="inline-form" aria-label="Manual review queues">
          <Link className={appeals ? "outline-button" : "green-button"} href={path} aria-current={!appeals ? "page" : undefined}>Submissions</Link>
          <Link className={appeals ? "green-button" : "outline-button"} href={`${path}?view=appeals`} aria-current={appeals ? "page" : undefined}>Appeals</Link>
        </nav>
        {appeals ? <PendingAppeals token={token} q={q} cursor={searchValue(search.cursor)} />
          : <PendingSubmissions token={token} q={q} selected={searchValue(search.selected)} />}
      </main>
    </>
  );
}

async function PendingSubmissions({ token, selected, q }: { token: string; selected?: string; q?: string }) {
  const reviews = await api<Schema["ReviewItem"][]>("/api/v1/admin/reviews", {}, token);
  const matches = reviews.filter((item) => !q || `${item.name} ${item.operator_name}`.toLowerCase().includes(q.trim().toLowerCase()));
  const item = matches.find((review) => review.id === selected) ?? matches[0];

  return <>
    <div className="review-tabs"><span>Pending submissions ({matches.length})</span></div>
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
          <ul className="activity-list">{item.findings?.map((finding) => <li key={finding}>{displayCopy(finding)}</li>)}</ul>
        </div>}
        <dl className="review-facts">
          {Object.entries(item.details).map(([label, detail]) => <div className="tinted-panel" key={label}>
            <dt>{label}</dt><dd>{detail}</dd>
          </div>)}
        </dl>
        <TechnicalChecks checks={item.technical_checks} />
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
        {item.verification_mode === "operator_ai" ? <div className="tinted-panel">
          <h3>Automatic AI credential review</h3><p>The operator's required documents were checked automatically. The results above explain why this submission needs a manual decision.</p>
        </div> : <DocumentAIReview item={item} token={token} />}
        <WorkflowForm key={item.id} action={decideReview}>
          <input type="hidden" name="revision_id" value={item.id} />
          <input type="hidden" name="target" value={item.target} />
          <label className="field-label">Decision notes<textarea className="field" name="reason" rows={3} maxLength={500} placeholder="Required when rejecting a submission" /></label>
          <div className="inline-form">
            {item.status !== "under_review" && <button className="outline-button" type="submit" name="decision" value="start_review">Start review</button>}
            <button className="outline-button danger-button" type="submit" name="decision" value="reject" data-requires-reason="true">Reject</button>
            <button className="green-button" type="submit" name="decision" value="approve">Approve</button>
          </div>
        </WorkflowForm>
      </section> : <section className="surface roomy"><h2>No submissions to review</h2><p className="muted">New station and charger submissions will appear here.</p></section>}
    </div>
  </>;
}

async function PendingAppeals({ token, q, cursor }: { token: string; q?: string; cursor?: string }) {
  const filters = { view: "appeals", q };
  let page: Schema["AppealQueuePage"];
  try {
    page = await api(`/api/v1/admin/appeals/queue${query({ q, cursor })}`, {}, token);
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 422) throw error;
    return <div className="stack-list">
      <p className="form-error" role="alert">{error.message}</p>
      <Link className="outline-button" href={`${path}?view=appeals`}>Reset appeal queue</Link>
    </div>;
  }
  return <section className="stack-list">
    {page.entries.length ? <ul className="stack-list">
      {page.entries.map((appeal) => <li key={appeal.id} className="surface row-card">
        <div><h2>{appeal.name}</h2>
          <p className="muted">{appeal.operator_name} · {titleCase(appeal.target)} · Requested {istDate(appeal.requested_at)} {istTime(appeal.requested_at)} IST</p>
        </div>
        <Link className="outline-button" href={`${path}/appeals/${appeal.id}`}>Review appeal</Link>
      </li>)}
    </ul> : <Empty>{q ? "No pending appeals match this search." : "No appeals awaiting review."}</Empty>}
    {(cursor || page.older_cursor) && <nav className="inline-form" aria-label="Appeal queue pages">
      {cursor && <Link className="outline-button" href={path + query(filters)}>Newest appeals</Link>}
      {page.older_cursor && <Link className="outline-button" href={path + query({ ...filters, cursor: page.older_cursor })}>Older appeals</Link>}
    </nav>}
    <Link className="outline-button" href="/admin/appeals">Appeal history</Link>
  </section>;
}
