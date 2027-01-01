import Link from "next/link";
import { api, requireWorkspace } from "@/lib/api";
import { istDate } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";
import { saveOperatorProfile } from "@/app/operations-actions";
import { contactPhonePattern } from "@/lib/form-validation";
import { WorkflowForm } from "@/app/workflow-form";
import { documentLabel } from "@/app/evidence-ui";
import { ActiveSessions, memberSince, PasswordSecurity, ProfileAvatar, ProfileBreadcrumb, ProfileIcon, ProfilePage } from "@/app/profile-ui";
import { PayoutDestinationField } from "../profile-fields";

const documentIcons: Record<string, string> = {
  business_registration: "document-business", signatory_id: "document-id", identity_proof: "document-id",
  property_permission: "document-property", utility_bill: "document-utility",
};

const documentStatus = (outcome: string | null) => {
  if (outcome === "pass") return { label: "AI verified", style: "green" };
  if (outcome === "queued" || outcome === "running") return { label: "AI verification pending", style: "subtle" };
  if (outcome === "error" || outcome === "manual") return { label: "Manual review required", style: "amber" };
  if (outcome === "consent_required") return { label: "Re-upload required", style: "amber" };
  if (outcome === "awaiting_station") return { label: "Awaiting station address", style: "subtle" };
  if (outcome === "fail") return { label: "Evidence needs correction", style: "amber" };
  if (outcome === "manual" || outcome === "duplicate") return { label: "Manual review", style: "amber" };
  return { label: "Awaiting listing review", style: "subtle" };
};

export default async function OperatorProfilePage() {
  const { account, token } = await requireWorkspace("operator");
  const [profile, security, evidence] = await Promise.all([
    api<Schema["OperatorProfile"]>("/api/v1/operator/profile", {}, token),
    api<Schema["AccountSecurity"]>("/api/v1/auth/security", {}, token),
    api<Schema["OperatorDocuments"]>("/api/v1/operator/documents", {}, token),
  ]);
  const current = new Map(evidence.documents.filter((document) => document.is_current).map((document) => [document.document_type, document]));
  const required = evidence.policy.required_documents;
  const uploaded = required.filter((type) => current.has(type)).length;
  const typeLabel = profile.operator_type === "authorized" ? "Authorized company" : "Private host";
  const title = "Operator Profile & Documents";
  return <ProfilePage account={account} title={title} description="Manage your business identity, personal contact details and submitted verification documents."
    breadcrumb={<ProfileBreadcrumb href="/operator" title={title} />}
    actions={<><span className={`badge ${uploaded === required.length ? "green" : "amber"}`}>
      {uploaded === required.length ? "Required documents uploaded" : "Documents incomplete"}</span>
      <Link className="outline-button icon-button" href="#operator-contact"><ProfileIcon name="operator-edit" />Edit Profile</Link></>}>
    <div className="profile-grid">
      <aside className="profile-sidebar">
        <section className="surface profile-card">
          <div className="profile-identity"><ProfileAvatar name={profile.company} />
            <div><h2>{profile.company}</h2><span className="badge subtle">{typeLabel} · B2B Host</span>
              <p className="muted">Member since {memberSince(security.created_at)}</p></div></div>
          <div className="operator-profile-metrics">
            <div><strong>{profile.active_station_count ?? 0}</strong><small>Active stations</small></div>
            <div><strong>{profile.approved_charger_count ?? 0}</strong><small>Approved chargers</small></div>
            <div><strong>{profile.average_rating == null ? "—" : `${profile.average_rating.toFixed(1)} ★`}</strong><small>Avg rating</small></div>
          </div>
        </section>
        <section className="surface profile-card" id="operator-contact">
          <h2 className="profile-card-title">Personal &amp; Contact Information</h2>
          <WorkflowForm action={saveOperatorProfile}>
            <div className="profile-fields">
              <label className="field-label">Contact person<input className="field" name="display_name" defaultValue={profile.display_name} maxLength={120} required /></label>
              <label className="field-label">Business or host name<input className="field" name="company" defaultValue={profile.company} maxLength={120} required /></label>
              <label className="field-label">Operator type<input className="field" value={typeLabel} readOnly /></label>
              <label className="field-label">Email address<input className="field" type="email" value={profile.email} readOnly /></label>
              <label className="field-label">Phone number (optional)<input className="field" type="tel" name="phone" autoComplete="tel"
                defaultValue={profile.phone ?? ""} placeholder="+919000001001" maxLength={16} pattern={contactPhonePattern}
                title="Enter + and the country code, followed by digits with no spaces or hyphens." /></label>
              <PayoutDestinationField value={profile.payout_destination} />
            </div>
            <button className="green-button" type="submit">Save profile</button>
          </WorkflowForm>
        </section>
      </aside>
      <div className="profile-content">
        <section className="surface profile-card">
          <div className="card-heading profile-documents-heading"><div><h2 className="profile-card-title">Submitted Verification Documents</h2>
            <p className="muted">Evidence captured for listing verification and admin review.</p></div>
            <small>{uploaded} of {required.length} required uploaded</small>
          </div>
          <ul className="profile-document-list">
            {evidence.policy.allowed_documents.map((type) => {
              const document = current.get(type);
              const status = document ? documentStatus(document.ai_status ?? document.verification_outcome) : {
                label: required.includes(type) ? "Required" : "Optional", style: "subtle",
              };
              return <li className="profile-document-row" key={type}>
                <span className={`profile-document-icon ${status.style === "amber" ? "profile-document-review" : ""}`}><ProfileIcon name={documentIcons[type] ?? "document-business"} /></span>
                <div className="profile-document-copy"><strong>{documentLabel(type)}</strong>
                  {document ? <p className="muted"><code>{document.filename}</code> · Uploaded {istDate(document.created_at)}</p> :
                    <p className="muted">Upload a document for review.</p>}</div>
                <span className={`badge ${status.style}`}>{status.label}</span>
                <div className="profile-document-actions">
                  {document && <a className="outline-button" href={`/api/operator-documents/${document.id}`}>Download</a>}
                  <Link className="outline-button" href={`/operator/documents#document-${type}`}>{document ? "Replace" : "Upload"}</Link>
                </div>
              </li>;
            })}
          </ul>
          <div className="profile-info"><ProfileIcon name="operator-lock" />
            <p>Documents are available to you and authorized admins. New versions are used in future listing verification.</p></div>
          <Link className="breadcrumb" href="/operator/documents">View all document versions →</Link>
        </section>
        <PasswordSecurity security={security} operator />
        <ActiveSessions security={security} />
      </div>
    </div>
  </ProfilePage>;
}
