import { displayCopy } from "@/lib/display-copy";
import type { Schema } from "@/lib/contracts";
import { istDate, titleCase } from "@/lib/booking-ui";
import { Status } from "./operations-ui";

export const companyDocuments = ["business_registration", "signatory_id"] as const;
export const hostDocuments = ["identity_proof", "property_permission", "utility_bill"] as const;

const labels: Record<string, string> = {
  business_registration: "Business registration or license",
  signatory_id: "Authorized signatory ID",
  identity_proof: "Identity proof",
  property_permission: "Property ownership or permission proof",
  utility_bill: "Recent utility bill",
  setup_photo: "Charging setup photo",
  installation_photo: "Installation photo",
  charger_datasheet: "Charger specification or datasheet",
  charger_photo: "Charger and connector photo",
  legacy_sample: "Other supporting document",
};

export function documentLabel(type: string) {
  return labels[type] ?? titleCase(type);
}

export function DocumentLink({ document, profile = false }: { document: Schema["EvidenceFile"]; profile?: boolean }) {
  const collection = profile ? "operator-documents" : "proofs";
  return <a className="outline-button" href={`/api/${collection}/${document.id}`}>Download {document.filename}</a>;
}

export function TechnicalChecks({ checks = [] }: { checks?: Schema["TechnicalCheck"][] }) {
  if (!checks.length) return null;
  return <section className="stack-list">
    <h3>Listing risk checks</h3>
    <ul className="activity-list">{checks.map((check) => <li key={check.check_type}>
      <div className="card-heading"><strong>{titleCase(check.check_type)}</strong>
        <span className={`badge ${check.outcome === "pass" ? "green" : check.outcome === "manual" ? "amber" : "subtle"}`}>
          {check.outcome === "manual" ? "Review needed" : titleCase(check.outcome)}
        </span></div>
      <p>{displayCopy(check.explanation)} <span className="muted">· {titleCase(check.risk)} risk</span></p>
    </li>)}</ul>
  </section>;
}

export function EvidenceDocuments({ documents, operatorDocuments, required, checks = [] }: {
  documents: Schema["EvidenceFile"][];
  operatorDocuments: Schema["EvidenceFile"][];
  required: Schema["EvidenceFile"]["document_type"][];
  checks?: Schema["EvidenceCheck"][];
}) {
  const attached = new Set([...documents, ...operatorDocuments].map((document) => document.document_type));
  const missing = required.filter((type) => !attached.has(type));
  const result = new Map(checks.map((check) => [check.document_id, check]));
  const groups = [
    { heading: "Listing documents", files: documents, profile: false },
    { heading: "Operator documents at submission", files: operatorDocuments, profile: true },
  ];
  return <div className="stack-list">
    {missing.length > 0 && <div className="tinted-panel"><strong>Missing required documents</strong>
      <ul className="activity-list">{missing.map((type) => <li key={type}>{documentLabel(type)}</li>)}</ul>
    </div>}
    {groups.map(({ heading, files, profile }) => <section key={heading}><h3>{heading}</h3>
        {files.length ? <ul className="stack-list">{files.map((document) => {
          const check = result.get(document.id);
          return <li className="tinted-panel" key={document.id}>
            <div className="card-heading"><strong>{documentLabel(document.document_type)}</strong>{check && <Status status={check.outcome} />}</div>
            {check && <p>{displayCopy(check.explanation)}</p>}
            <p className="muted">Uploaded {istDate(document.created_at)}</p>
            <DocumentLink document={document} profile={profile} />
          </li>;
        })}</ul> : <p className="muted">No documents attached.</p>}
      </section>)}
  </div>;
}

export function ProfileDocumentResult({ document }: { document: Schema["OperatorDocumentRecord"] }) {
  const labels: Record<string, string> = { pass: "AI verified", manual: "AI flagged · manual review", error: "AI unavailable · manual review",
    queued: "Queued for AI review", running: "AI review in progress", consent_required: "Upload document for verification",
    awaiting_station: "Awaiting station address" };
  return <>
    <div className="card-heading"><strong>{documentLabel(document.document_type)}</strong>
      {document.ai_status ? <span className={`badge ${document.ai_status === "pass" ? "green" : "amber"}`}>{labels[document.ai_status] ?? titleCase(document.ai_status)}</span>
        : document.verification_outcome ? <Status status={document.verification_outcome} /> : <Status status="awaiting listing review" />}</div>
    <p className="muted">Uploaded {istDate(document.created_at)}{document.checked_at && ` · Checked ${istDate(document.checked_at)}`}</p>
    {!!document.ai_findings?.length && <ul className="activity-list">{document.ai_findings.map((finding, index) => <li key={index}>{displayCopy(finding)}</li>)}</ul>}
    <DocumentLink document={document} profile />
  </>;
}
