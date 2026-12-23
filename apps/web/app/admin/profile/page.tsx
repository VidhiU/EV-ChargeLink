import { api, requireWorkspace } from "@/lib/api";
import { istDate, istTime } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";
import { ActiveSessions, PasswordSecurity, ProfileAvatar, ProfileIcon, ProfilePage, ProfileSignOut } from "@/app/profile-ui";

export default async function AdminProfilePage() {
  const { account, token } = await requireWorkspace("admin");
  const security = await api<Schema["AccountSecurity"]>("/api/v1/auth/security", {}, token);
  const lastLogin = security.last_signed_in_at ? `${istDate(security.last_signed_in_at)}, ${istTime(security.last_signed_in_at)} IST` : "—";
  return <ProfilePage account={account} title="Admin Profile & Security"
    description="Manage your internal administrator credentials, active session security and governance audit identity."
    badge={<span className="badge green"><span className="status-dot" />Full Governance Access</span>}
    actions={<ProfileSignOut label="Log Out" outline />}>
    <div className="profile-grid">
      <aside className="profile-sidebar">
        <section className="surface profile-card">
          <div className="profile-identity"><ProfileAvatar name={security.display_name} />
            <div><h2>{security.display_name}</h2><p className="muted">Platform Administrator</p>
              <span className="badge green">Active · Provisioned internally</span></div>
          </div>
          <dl className="profile-identity-facts">
            <div><dt>Admin ID</dt><dd title={account.id}>{account.id.slice(0, 8).toUpperCase()}</dd></div>
            <div><dt>Email</dt><dd>{security.email}</dd></div>
            <div><dt>Phone</dt><dd>{security.phone ?? "—"}</dd></div>
          </dl>
        </section>
        <section className="surface profile-card">
          <h2 className="profile-card-title"><ProfileIcon name="admin-governance" />Governance Activity Summary</h2>
          <dl className="profile-governance-list">
            <div><dt><ProfileIcon name="admin-revocations" />Approval revocations</dt><dd>{security.approval_revocations ?? 0}</dd></div>
            <div><dt><ProfileIcon name="admin-resolved" />Escalated complaints resolved</dt><dd>{security.escalated_resolutions ?? 0}</dd></div>
            <div><dt><ProfileIcon name="admin-clock" />Last sign-in</dt><dd>{lastLogin}</dd></div>
          </dl>
        </section>
        <section className="surface profile-card profile-logout-card">
          <ProfileSignOut label="Log Out of Admin Portal" />
          <p className="muted">Signing out ends your current session and records the event in the audit log.</p>
        </section>
      </aside>
      <div className="profile-content">
        <section className="surface profile-card">
          <div className="card-heading"><h2 className="profile-card-title"><ProfileIcon name="admin-contact" />Personal &amp; Internal Contact Details</h2>
            <span className="badge subtle icon-button"><ProfileIcon name="admin-readonly" />Read-Only</span></div>
          <dl className="profile-facts-grid">
            <div><dt>Name</dt><dd>{security.display_name}</dd></div>
            <div><dt>Internal email</dt><dd>{security.email}</dd></div>
            <div><dt>Phone number</dt><dd>{security.phone ?? "—"}</dd></div>
            <div><dt>Role</dt><dd>Platform administrator</dd></div>
          </dl>
          <div className="profile-info"><ProfileIcon name="admin-info" /><p>Admin accounts are provisioned internally with governance access.</p></div>
        </section>
        <PasswordSecurity security={security} />
        <ActiveSessions security={security} />
      </div>
    </div>
  </ProfilePage>;
}
