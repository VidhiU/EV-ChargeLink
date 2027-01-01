import type { Schema } from "@/lib/contracts";
import { api } from "@/lib/api";
import { istDate, istTime } from "@/lib/booking-ui";
import { checkReviewDocument } from "@/app/booking-actions";
import { documentLabel } from "@/app/evidence-ui";
import { Status } from "@/app/operations-ui";
import { WorkflowForm } from "@/app/workflow-form";

const failures = {
  pdf_error: "The app could not render this PDF. Try again or open the original for manual review.",
  ocr_error: "The app could not read this sample image. Try again or review it manually.",
  timeout: "NVIDIA timed out. Try again or review the file manually.",
  rate_limit: "NVIDIA reached the rate limit. Try again later.",
  provider_error: "NVIDIA could not process this request. Check the API key and try again.",
  invalid_result: "NVIDIA returned an incomplete or unreadable result. Try again or review the file manually.",
};
const readability = { clear: "Clear", partial: "Partly readable", poor: "Hard to read" };
const visual = { no_obvious_issues: "No obvious issues spotted", possible_anomaly: "Possible visual anomaly", uncertain: "Needs a closer look" };
const expiry = { appears_expired: "Appears expired", appears_current: "Appears current", not_readable_or_applicable: "Unreadable, absent or not applicable" };
const fieldLabels = { business_name: "Business name", contact_name: "Operator contact name", station_address: "Station address" };
const comparisonOutcomes = {
  match: { label: "Matches submission", tone: "green" },
  possible_mismatch: { label: "Possible mismatch", tone: "amber" },
  not_found: { label: "Not found in document", tone: "subtle" },
  uncertain: { label: "Manual check needed", tone: "amber" },
  not_submitted: { label: "Value unavailable at submission", tone: "subtle" },
};
const identifierLabels = { cin: "CIN", gstin: "GSTIN", udyam: "Udyam registration", pan: "PAN", aadhaar: "Aadhaar" };
const identifierOutcomes = {
  format_ok: { label: "Matches expected format", tone: "green" },
  invalid_format: { label: "Unexpected format", tone: "amber" },
  missing: { label: "Supported number not found", tone: "subtle" },
  masked: { label: "Masked number", tone: "subtle" },
  uncertain: { label: "Manual check needed", tone: "amber" },
};

export async function DocumentAIReview({ item, token }: { item: Schema["ReviewItem"]; token: string }) {
  const files = [
    ...(item.operator_documents ?? []).map((file) => ({ ...file, source: "profile" })),
    ...(item.documents ?? []).map((file) => ({ ...file, source: "listing" })),
  ].filter((file) => file.document_type !== "legacy_sample");
  if (!files.length) return null;
  const page = await api<Schema["DocumentReviewPage"]>(`/api/v1/admin/reviews/${item.target}/${item.id}/document-ai`, {}, token);
  if (page.availability === "unavailable") return null;
  const results = new Map(page.reviews.map((result) => [`${result.source}:${result.document_id}`, result]));
  const candidates = files.filter((file) => {
    const result = results.get(`${file.source}:${file.id}`);
    return !result || result.retryable;
  });

  return <section className="tinted-panel stack-list" aria-labelledby="document-ai-heading">
    <h3 id="document-ai-heading">AI document review</h3>
    <p className="muted">The app sends extracted text to NVIDIA to identify the document and read its expiry, name, address and identifiers. ChargeLink checks identifier formats and compares relevant fields against the submitted details. Inspect the original before making a decision.</p>
    {page.availability === "disabled" && <p className="muted">NVIDIA review is disabled in this environment.</p>}
    {page.availability === "ready" && candidates.length > 0 && <WorkflowForm key={item.id} action={checkReviewDocument}>
      <input type="hidden" name="target" value={item.target} />
      <input type="hidden" name="revision_id" value={item.id} />
      <label className="field-label">Sample document
        <select className="field" name="document" required defaultValue="">
          <option value="" disabled>Choose a PDF, JPEG, PNG or WebP sample</option>
          {candidates.map((file) => <option key={`${file.source}:${file.id}`} value={`${file.source}:${file.id}`}>
            {documentLabel(file.document_type)} · {file.filename}
          </option>)}
        </select>
      </label>
      <p className="muted">PDFs can have up to five pages and must open without a password.</p>
      <label className="inline-form">
        <input type="checkbox" name="synthetic_confirmed" required />
        I confirm this is a synthetic sample and its extracted text can be sent to NVIDIA for review.
      </label>
      <button className="outline-button" type="submit">Run AI check</button>
    </WorkflowForm>}
    {!!page.identifier_comparisons?.length && <section className="surface roomy stack-list" aria-label="Identifiers across documents">
      <h4>Identifiers across documents</h4>
      <p className="muted">Operator identity proof and property permission</p>
      <dl className="review-facts">{page.identifier_comparisons.map(({ kind, outcome }) => <div key={kind}>
        <dt>{identifierLabels[kind]}</dt>
        <dd><span className={`badge ${outcome === "match" ? "green" : "amber"}`}>
          {outcome === "match" ? "Matches across documents" : "Possible conflict across documents"}
        </span></dd>
      </div>)}</dl>
    </section>}
    {page.reviews.length > 0 && <ul className="stack-list">{page.reviews.map((result) => {
      const file = files.find((file) => file.id === result.document_id && file.source === result.source);
      const observation = result.observation;
      return <li className="surface roomy stack-list" key={`${result.source}:${result.document_id}`}>
        <div className="card-heading"><strong>{file ? documentLabel(file.document_type) : "Sample document"}</strong>
          <Status status={result.status === "running" && result.retryable ? "interrupted" : result.status} />
        </div>
        {observation && <dl className="review-facts">
          <div><dt>Detected document type</dt><dd>{observation.detected_type === "unclear" ? "Unclear" : documentLabel(observation.detected_type)}</dd>
            {file && observation.detected_type !== "unclear" && observation.detected_type !== file.document_type && <dd>Compare with the uploaded category</dd>}</div>
          <div><dt>{observation.method === "vision" ? "Readability" : "Text readability"}</dt><dd>{readability[observation.readability]}</dd></div>
          {observation.pdf_pages != null && <div><dt>PDF pages with readable text</dt><dd>{observation.pdf_pages_with_text} of {observation.pdf_pages}</dd></div>}
          <div><dt>Visual review</dt><dd>{observation.method === "vision" ? visual[observation.visual_review] : "Manual inspection required"}</dd></div>
          <div><dt>Expiry</dt><dd>{expiry[observation.expiry]}</dd></div>
        </dl>}
        {!!observation?.field_checks?.length && <section className="stack-list" aria-label="Comparison with submitted details">
          <h4>Comparison with submitted details</h4>
          <dl className="review-facts">{observation.field_checks.map(({ field, outcome }) => {
            const resultLabel = comparisonOutcomes[outcome];
            return <div key={field}>
              <dt>{fieldLabels[field]}</dt>
              <dd><span className={`badge ${resultLabel.tone}`}>{resultLabel.label}</span></dd>
              {page.submitted_details?.[field] && <dd>{page.submitted_details[field]}</dd>}
            </div>;
          })}</dl>
        </section>}
        {!!observation?.identifier_checks?.length && <section className="stack-list" aria-label="Identifier format checks">
          <h4>Identifier format checks</h4>
          <dl className="review-facts">{observation.identifier_checks.map(({ kind, outcome }) => {
            const resultLabel = identifierOutcomes[outcome];
            return <div key={kind ?? "supported"}>
              <dt>{kind ? identifierLabels[kind] : "Supported identifiers"}</dt>
              <dd><span className={`badge ${resultLabel.tone}`}>{resultLabel.label}</span></dd>
            </div>;
          })}</dl>
        </section>}
        {observation?.method === "ocr_only" && <p>The sample had too little readable text for an NVIDIA check.</p>}
        {result.failure && <p>{failures[result.failure]}</p>}
        {result.status === "running" && <p>{result.retryable ? "You can retry this check." : "Refresh to see the result."}</p>}
        {result.completed_at && <p className="muted">{result.model} · {istDate(result.completed_at)} {istTime(result.completed_at)} IST</p>}
      </li>;
    })}</ul>}
  </section>;
}
