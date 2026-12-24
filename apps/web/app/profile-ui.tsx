import Link from "next/link";
import type { Identity, Schema, Vehicle } from "@/lib/contracts";
import { istDate, istTime } from "@/lib/booking-ui";
import { WorkspaceHeader } from "./workspace-header";
import { WorkflowForm } from "./workflow-form";
import { accountSecurityAction, signOut } from "./actions";

export type Security = Schema["AccountSecurity"];

export function ProfileIcon({ name }: { name: string }) {
  // Original Figma exports retain their intrinsic width and height.
  // eslint-disable-next-line @next/next/no-img-element
  return <img className="profile-icon" src={`/design/profile/${name}.svg`} alt="" />;
}

export function initials(name: string) {
  return name.trim().split(/\s+/).slice(0, 2).map((part) => part[0]?.toUpperCase()).join("");
}

export function memberSince(date: string) {
  return new Intl.DateTimeFormat("en-IN", { month: "short", year: "numeric", timeZone: "Asia/Kolkata" }).format(new Date(date));
}

export function ProfilePage({ account, title, description, children, actions, badge, breadcrumb, vehicle }: {
  account: Identity; title: string; description: string; children: React.ReactNode;
  actions?: React.ReactNode; badge?: React.ReactNode; breadcrumb?: React.ReactNode; vehicle?: Vehicle;
}) {
  return <>
    <WorkspaceHeader account={account} active={`/${account.role}/profile`} vehicle={vehicle} />
    <main className={`flow-page profile-page profile-${account.role}`}>
      {breadcrumb && <nav className="profile-breadcrumb" aria-label="Breadcrumb">{breadcrumb}</nav>}
      <div className="profile-heading">
        <div><div className="profile-title"><h1>{title}</h1>{badge}</div><p className="muted">{description}</p></div>
        {actions && <div className="inline-form profile-heading-actions">{actions}</div>}
      </div>
      {children}
    </main>
  </>;
}

export function ProfileBreadcrumb({ href, title, driver = false }: { href: string; title: string; driver?: boolean }) {
  return <><Link href={href}>{driver && <ProfileIcon name="driver-home" />}{driver ? "Home" : "Station Hub"}</Link>
    {driver ? <span aria-hidden="true">/</span> : <ProfileIcon name="operator-chevron" />}<span>{title}</span></>;
}

export function ProfileAvatar({ name, driver = false }: { name: string; driver?: boolean }) {
  return <span className={`profile-avatar ${driver ? "profile-avatar-driver" : ""}`}>
    {driver ? <ProfileIcon name="driver-avatar" /> : initials(name)}
  </span>;
}

export function ProfileSignOut({ label, outline = false }: { label: string; outline?: boolean }) {
  return <form action={signOut}><button type="submit" className={outline ? "outline-button danger-button icon-button" : "profile-logout-button"}>
    <ProfileIcon name={outline ? "logout-red" : "logout-white"} />{label}
  </button></form>;
}

export function EmailVerification({ security }: { security: Security }) {
  return <div className="profile-auth-method">
    <div><strong>Registered email</strong><p className="muted">{security.email}</p>
      {security.email_verified_at ? <span className="badge green">Verified {istDate(security.email_verified_at)}</span> :
        <span className="badge subtle">{security.can_change_password ? "Email unverified" : "Shared demo email"}</span>}
      {security.can_change_password && !security.email_verified_at && !security.email_verification_available &&
        <p className="muted">Email delivery is unavailable.</p>}
    </div>
    {!security.email_verified_at && security.email_verification_available && <WorkflowForm action={accountSecurityAction}>
      <input type="hidden" name="action" value="request-email-verification" />
      <button className="outline-button" type="submit">Send verification link</button>
    </WorkflowForm>}
  </div>;
}

export function PasswordSecurity({ security, operator = false }: { security: Security; operator?: boolean }) {
  return <section className="surface profile-card profile-password">
    <h2 className="profile-card-title"><ProfileIcon name={operator ? "operator-security" : "admin-security"} />
      {operator ? "Account & Login Security" : "Password & Authentication"}</h2>
    <div className="password-security-row">
      <div><small className="profile-caption">Current password</small><div className="password-preview">
        <strong aria-label="Password protected">••••••••••••</strong>
        <span className="muted">{security.password_changed_at ? `Changed ${istDate(security.password_changed_at)}` : "Set at account creation"}</span>
      </div></div>
      {security.can_change_password ? <details className="password-change">
        <summary className="outline-button icon-button"><ProfileIcon name="admin-key" />Change password</summary>
        <WorkflowForm action={accountSecurityAction} resetOnSuccess>
          <input type="hidden" name="action" value="change-password" />
          <label className="field-label">Current password<input className="field" type="password" name="current_password"
            autoComplete="current-password" maxLength={256} required /></label>
          <div className="form-grid">
            <label className="field-label">New password<input className="field" type="password" name="new_password"
              autoComplete="new-password" minLength={12} maxLength={256} required /></label>
            <label className="field-label">Confirm new password<input className="field" type="password" name="confirm_password"
              autoComplete="new-password" minLength={12} maxLength={256} required /></label>
          </div>
          <p className="muted">Use at least 12 characters. Changing your password signs out your other sessions.</p>
          <button className="green-button" type="submit">Update password</button>
        </WorkflowForm>
      </details> : <span className="badge subtle">Shared demo password</span>}
    </div>
    <div className="profile-auth-method"><div><strong>Authentication method</strong><p className="muted">Email and password. Access sessions expire after eight hours.</p></div>
      <span className="badge green">JWT session</span></div>
    <EmailVerification security={security} />
    {operator && <ProfileSignOut label="Log Out of Operator Portal" />}
  </section>;
}

export function ActiveSessions({ security }: { security: Security }) {
  return <section className="surface profile-card stack-list" id="active-sessions">
    <div className="card-heading"><h2 className="profile-card-title"><ProfileIcon name="admin-sessions" />Active Sessions</h2>
      <WorkflowForm action={accountSecurityAction} className="profile-inline-form">
        <input type="hidden" name="action" value="revoke-all" />
        <button type="submit" className="outline-button icon-button"><ProfileIcon name="admin-logout-all" />Log out of all devices</button>
      </WorkflowForm>
    </div>
    <ul className="profile-session-list">
      {security.sessions.map((session) => <li className="profile-session" key={session.id}>
        <span className="profile-document-icon"><ProfileIcon name="admin-device" /></span>
        <div className="profile-session-copy"><div className="inline-form"><strong>{session.client_label ?? "Existing sign-in"}</strong>
          {session.current && <span className="badge green">Current Session</span>}</div>
          <p className="muted">Signed in {istDate(session.created_at)}, {istTime(session.created_at)} IST</p>
          <p className="muted">Expires {istDate(session.expires_at)}, {istTime(session.expires_at)} IST</p>
        </div>
        {session.current ? <ProfileSignOut label="Sign out" outline /> : <WorkflowForm action={accountSecurityAction} className="profile-inline-form">
          <input type="hidden" name="action" value="revoke-session" />
          <input type="hidden" name="session_id" value={session.id} />
          <button type="submit" className="outline-button danger-button icon-button"><ProfileIcon name="admin-revoke" />Revoke</button>
        </WorkflowForm>}
      </li>)}
      {!security.sessions.length && <li className="muted">No active sessions.</li>}
    </ul>
  </section>;
}
