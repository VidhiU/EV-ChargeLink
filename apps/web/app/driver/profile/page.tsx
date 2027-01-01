import Link from "next/link";
import { api, requireWorkspace } from "@/lib/api";
import { contactPhonePattern } from "@/lib/form-validation";
import type { Schema } from "@/lib/contracts";
import { WorkflowForm } from "@/app/workflow-form";
import { saveDriverProfile } from "@/app/booking-actions";
import { ActiveSessions, EmailVerification, memberSince, PasswordSecurity, ProfileAvatar, ProfileBreadcrumb, ProfileIcon, ProfilePage } from "@/app/profile-ui";
import { OnboardingShell } from "../onboarding-shell";

const title = "Driver Profile & Settings";

export default async function DriverProfile({ searchParams }: { searchParams: Promise<{ tab?: string }> }) {
  const { account, token } = await requireWorkspace("driver");
  const [profile, vehicles, security] = await Promise.all([
    api<Schema["DriverProfile"]>("/api/v1/driver/profile", {}, token),
    api<Schema["VehicleSummary"][]>("/api/v1/driver/vehicles", {}, token),
    api<Schema["AccountSecurity"]>("/api/v1/auth/security", {}, token),
  ]);
  if (!vehicles.length) return <OnboardingShell account={account} step={1}><h1>Your profile</h1>
    <p className="muted">Manage the contact information associated with your account.</p>
    <WorkflowForm action={saveDriverProfile}>
      <label className="field-label">Name<input className="field" name="display_name" defaultValue={profile.display_name} maxLength={120} required /></label>
      <label className="field-label">Registered email<input className="field" type="email" value={profile.email} readOnly /></label>
      <label className="field-label">Contact number (optional)<input className="field" name="phone" type="tel" autoComplete="tel"
        defaultValue={profile.phone ?? ""} placeholder="+91" maxLength={16}
        pattern={contactPhonePattern} title="Enter + and the country code, followed by digits with no spaces or hyphens." /></label>
      <p className="field-hint">Include your country code, such as +91 for India.</p>
      <button className="green-button" type="submit">Continue to vehicle details →</button>
    </WorkflowForm>
    <EmailVerification security={security} />
  </OnboardingShell>;

  const tab = (await searchParams).tab === "security" ? "security" : "personal";
  const vehicle = vehicles.find((item) => item.is_default) ?? vehicles[0];
  return <ProfilePage account={account} title={title} description="Manage your personal details, registered vehicles and account security."
    vehicle={vehicle} breadcrumb={<ProfileBreadcrumb href="/driver" title={title} driver />}
    actions={tab === "personal" && <>
      <button className="profile-discard" type="reset" form="driver-profile-form">Discard</button>
      <button className="green-button icon-button" type="submit" form="driver-profile-form"><ProfileIcon name="driver-save" />Save Changes</button>
    </>}>
    <div className="profile-grid driver-profile-grid">
      <aside className="profile-sidebar">
        <section className="surface driver-identity-card">
          <ProfileAvatar name={profile.display_name} driver />
          <div><strong>{profile.display_name}</strong><p className="green-text profile-caption">Driver account</p>
            <p className="muted">Member since {memberSince(security.created_at)}</p></div>
        </section>
        <nav className="profile-tab-menu" aria-label="Driver profile navigation">
          <Link href="/driver/profile" aria-current={tab === "personal" ? "page" : undefined}>
            <ProfileIcon name="driver-personal" /><span>Personal Information</span>{tab === "personal" && <span className="status-dot" aria-hidden="true" />}</Link>
          <Link href="/driver/vehicles"><ProfileIcon name="driver-fleet" /><span>Registered Fleet</span><small className="badge subtle">{vehicles.length} {vehicles.length === 1 ? "EV" : "EVs"}</small></Link>
          <Link href={`/driver?vehicle=${vehicle.id}`}><ProfileIcon name="driver-preferences" /><span>Compatible stations</span><ProfileIcon name="driver-chevron" /></Link>
          <Link href="/driver/payments"><ProfileIcon name="driver-payment" /><span>Payment history</span></Link>
          <Link href="/driver/profile?tab=security" aria-current={tab === "security" ? "page" : undefined}>
            <ProfileIcon name="driver-security" /><span>Security &amp; Auth</span>{tab === "security" ? <span className="status-dot" aria-hidden="true" /> : <ProfileIcon name="driver-chevron" />}</Link>
          <Link href="/account/notifications"><ProfileIcon name="notification-bell" /><span>Notifications</span></Link>
        </nav>
        <section className="profile-vehicle-summary">
          <div className="card-heading"><small className="profile-caption">Default vehicle</small><ProfileIcon name="driver-energy" /></div>
          <h2>{vehicle.make} {vehicle.model}</h2>
          <p><strong>{Number(vehicle.battery_kwh)} kWh</strong> · {vehicle.connector_type}</p>
          <p className="muted">{vehicle.registration_number}</p>
          <Link href="/driver/vehicles">Manage vehicles →</Link>
        </section>
      </aside>
      <div className="profile-content">
        {tab === "security" ? <><PasswordSecurity security={security} /><ActiveSessions security={security} /></> :
          <section className="surface profile-card driver-contact-card">
            <h2 className="profile-card-title">Personal Profile &amp; Contact</h2>
            <div className="driver-profile-banner">
              <span className="driver-profile-emblem"><ProfileIcon name="driver-profile-avatar" /></span>
              <div><h3>{profile.display_name}</h3><p className="muted">{profile.email}</p></div>
            </div>
            <WorkflowForm id="driver-profile-form" action={saveDriverProfile}>
              <div className="form-grid profile-fields">
                <label className="field-label">Full name<span className="profile-input-wrap"><input className="field" name="display_name"
                  defaultValue={profile.display_name} maxLength={120} autoComplete="name" required /><ProfileIcon name="driver-name" /></span></label>
                <label className="field-label">Contact number (optional)<span className="profile-input-wrap"><input className="field" name="phone"
                  type="tel" autoComplete="tel" defaultValue={profile.phone ?? ""} placeholder="+91" maxLength={16}
                  pattern={contactPhonePattern} title="Enter + and the country code, followed by digits with no spaces or hyphens." /><ProfileIcon name="driver-phone" /></span></label>
                <label className="field-label">Registered email<span className="profile-input-wrap"><input className="field" type="email"
                  value={profile.email} readOnly /><ProfileIcon name="driver-email" /></span></label>
                <label className="field-label">Default vehicle<input className="field" value={`${vehicle.make} ${vehicle.model} · ${vehicle.connector_type}`} readOnly /></label>
              </div>
              <p className="muted">Your registered email is your sign-in address.</p>
            </WorkflowForm>
            <EmailVerification security={security} />
          </section>}
      </div>
    </div>
  </ProfilePage>;
}
