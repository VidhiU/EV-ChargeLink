import Link from "next/link";
import type { Schema } from "@/lib/contracts";
import { documentLabel } from "@/app/evidence-ui";
import { VerificationRefresh } from "./verification-refresh";

export function requiredCredentials(evidence: Schema["OperatorDocuments"]) {
  return (evidence.policy.required_documents ?? []).map((type) => ({ type,
    document: evidence.documents.find((document) => document.is_current && document.document_type === type),
  }));
}

export function OperatorVerificationBanner({ evidence, pendingListing = false, hideWhenVerified = false }: {
  evidence: Schema["OperatorDocuments"];
  pendingListing?: boolean;
  hideWhenVerified?: boolean;
}) {
  const required = requiredCredentials(evidence);
  const missing = required.filter(({document}) => !document || document.ai_status === "consent_required");
  const pending = required.some(({document}) => ["queued", "running"].includes(document?.ai_status ?? ""));
  const manual = required.some(({document}) => ["manual", "error"].includes(document?.ai_status ?? ""));
  const verified = required.length > 0 && required.every(({document}) => document?.ai_status === "pass");
  if (verified && hideWhenVerified) return pendingListing ? <VerificationRefresh pending /> : null;
  const heading = missing.length ? "Action required · Verify your operator documents" : verified ? "AI-verified operator documents"
    : manual ? "Operator documents need manual review" : pending ? "AI verification in progress" : "Operator documents uploaded";
  const description = missing.length ? "Upload the required documents before submitting stations or chargers. New listings cannot be published until the documents are reviewed."
    : verified ? "Your credentials passed AI review. New listings can be published automatically after duplicate and technical checks."
    : manual ? "AI found an issue or could not complete verification. Submit your listing for admin review or upload corrected documents."
    : pending ? "Your documents are being checked automatically. You can submit your station now and follow the review status."
    : "Property permission is compared with the address when you submit a station.";
  return <section className={`surface roomy stack-list operator-verification-banner ${verified ? "verified" : ""}`} aria-label="Operator verification status">
    <VerificationRefresh pending={pending || pendingListing} />
    <div className="card-heading"><div><h2>{heading}</h2><p>{description}</p></div>
      <Link className={missing.length ? "green-button" : "outline-button"} href="/operator/documents">{missing.length ? "Upload required documents" : "View document status"}</Link></div>
    <div className="inline-form">{required.map(({type, document}) => <span className={`badge ${document?.ai_status === "pass" ? "green" : "amber"}`} key={type}>
      {documentLabel(type)} · {document?.ai_status === "pass" ? "AI verified" : !document || document.ai_status === "consent_required" ? "Required"
        : document.ai_status === "awaiting_station" ? "Awaiting station address" : ["queued", "running"].includes(document.ai_status ?? "") ? "Checking" : "Manual review"}
    </span>)}</div>
  </section>;
}
