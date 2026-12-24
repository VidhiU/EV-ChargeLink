import Link from "next/link";
import type { Identity, Vehicle } from "@/lib/contracts";
import { signOut } from "./actions";

const navigation = {
  driver: [["Find Stations", "/driver"], ["My Bookings", "/driver/bookings"], ["My Vehicles", "/driver/vehicles"],
    ["Payment history", "/driver/payments"], ["Complaints", "/driver/complaints"]],
  operator: [["Stations & Bays", "/operator"], ["Bookings & Slots", "/operator/bookings"],
    ["Complaints", "/operator/complaints"], ["Wallet & Payouts", "/operator/wallet"], ["Reviews", "/operator/reviews"]],
  admin: [["Dashboard", "/admin"], ["Review Queue", "/admin/reviews"],
    ["Operators & Stations", "/admin/accounts?role=operator"], ["Users", "/admin/accounts"], ["Complaints", "/admin/complaints"]],
};

const moreNavigation = {
  driver: [["Favorites", "/driver/favorites"]],
  operator: [["Withdrawals", "/operator/withdrawals"], ["Listing appeals", "/operator/appeals"],
    ["Verification documents", "/operator/documents"]],
  admin: [["Payments & Escrow", "/admin/payments"], ["Withdrawals", "/admin/withdrawals"],
    ["Platform Settings", "/admin/settings"], ["Verification", "/admin/verification"],
    ["Listing appeals", "/admin/appeals"], ["Audit Log", "/admin/audit"]],
};

export function WorkspaceHeader({ account, active, vehicle, minimal = false }: {
  account?: Identity;
  active?: string;
  vehicle?: Vehicle;
  minimal?: boolean;
}) {
  const role = account?.role;
  return (
    <header className={`workspace-topbar${role && !minimal ? " has-workspace-nav" : ""}${role === "driver" && !minimal ? " wide-topbar" : ""}`}>
      <div className="workspace-top-inner">
        <Link href={role ? `/${role}` : "/"} className="workspace-brand"
          aria-label={role === "admin" ? "ChargeLink Admin" : role === "operator" && !minimal ? "ChargeLink B2B" : "ChargeLink"}>
          <span aria-hidden="true" className={`workspace-bolt ${role === "driver" && !minimal ? "driver-bolt" : ""}`}>
            {/* These exported Figma SVGs retain their own root dimensions. */}
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={`/design/${role === "driver" && !minimal ? "driver" : role === "admin" ? "admin" : "operator"}-bolt.svg`} alt="" />
          </span>
          <span className="workspace-brand-name">Charge<span className={role === "driver" ? "green-text" : ""}>Link</span></span>
          {role === "admin" && <span className="badge subtle workspace-role-badge">Admin</span>}
          {role === "operator" && !minimal && <span className="badge subtle workspace-role-badge">B2B</span>}
        </Link>
        {role && !minimal && (
          <nav className="workspace-nav" aria-label={`${role} workspace`}>
            {navigation[role].map(([label, href]) => (
              <Link key={href} aria-current={href === active ? "page" : undefined} href={href}>{label}</Link>
            ))}
          </nav>
        )}
        {account && (
          <div className="workspace-account">
            {vehicle && <Link className="paired-vehicle" href="/driver/vehicles" title={`${vehicle.make} ${vehicle.model} · ${vehicle.connector_type}`}>
              <span className="paired-vehicle-name">{vehicle.make} {vehicle.model}</span>
              <span className="badge green">{vehicle.connector_type}</span>
            </Link>}
            {role && !minimal && <Link className="workspace-notification" href="/account/notifications" aria-label="Notifications" title="Notifications"
              aria-current={active === "/account/notifications" ? "page" : undefined}>
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src="/design/profile/notification-bell.svg" alt="" />
            </Link>}
            <Link className="profile-chip" title="Open account profile" aria-label="Open account profile" href={`/${account.role}/profile`}
              aria-current={active === `/${account.role}/profile` ? "page" : undefined}>
              <span className="initial" aria-hidden="true">{account.display_name.charAt(0).toUpperCase()}</span>
              <span className="profile-chip-name">{account.display_name.split(" ")[0]}</span>
            </Link>
            {role && !minimal && <details className={`workspace-menu${moreNavigation[role].some(([, href]) => href === active) ? " current" : ""}`}>
              <summary>More</summary>
              <nav aria-label="More workspace pages">
                {moreNavigation[role].map(([label, href]) => (
                  <Link key={href} href={href} aria-current={href === active ? "page" : undefined}>{label}</Link>
                ))}
              </nav>
            </details>}
            <form action={signOut}><button className="quiet-button" type="submit">Sign out</button></form>
          </div>
        )}
      </div>
    </header>
  );
}
