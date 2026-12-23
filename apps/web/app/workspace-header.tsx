import Link from "next/link";
import type { Identity, Vehicle } from "@/lib/contracts";
import { signOut } from "./actions";

const navigation = {
  driver: [["Find Stations", "/driver"], ["My Bookings", "/driver/bookings"], ["My Vehicles", "/driver/vehicles"]],
  operator: [["Stations & Bays", "/operator"], ["Bookings & Slots", "/operator/bookings"]],
  admin: [["Dashboard", "/admin"], ["Review Queue", "/admin/reviews"]],
};

const moreNavigation = {
  driver: [["Favorites", "/driver/favorites"], ["Payment history", "/driver/payments"], ["Complaints", "/driver/complaints"], ["My profile", "/driver/profile"]],
  operator: [["Complaints", "/operator/complaints"], ["Wallet & Payouts", "/operator/wallet"], ["Reviews", "/operator/reviews"], ["Listing appeals", "/operator/appeals"], ["Operator profile", "/operator/profile"], ["Verification documents", "/operator/documents"]],
  admin: [["Operators & Stations", "/admin/accounts?role=operator"], ["Users", "/admin/accounts"],
    ["Complaints", "/admin/complaints"], ["Payments & Escrow", "/admin/payments"], ["Withdrawals", "/admin/withdrawals"],
    ["Platform Settings", "/admin/settings"], ["Verification", "/admin/verification"], ["Listing appeals", "/admin/appeals"], ["Audit Log", "/admin/audit"],
    ["Profile & Security", "/admin/profile"]],
};

export function WorkspaceHeader({ account, active, vehicle, minimal = false }: {
  account?: Identity;
  active?: string;
  vehicle?: Vehicle;
  minimal?: boolean;
}) {
  const role = account?.role;
  return (
    <header className={`workspace-topbar ${role === "driver" && !minimal ? "wide-topbar" : ""}`}>
      <div className="workspace-top-inner">
        <Link href={role ? `/${role}` : "/"} className="workspace-brand">
          <span aria-hidden="true" className={`workspace-bolt ${role === "driver" && !minimal ? "driver-bolt" : ""}`}>
            {/* These exported Figma SVGs retain their own root dimensions. */}
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={`/design/${role === "driver" && !minimal ? "driver" : role === "admin" ? "admin" : "operator"}-bolt.svg`} alt="" />
          </span>
          <span>Charge<span className={role === "driver" ? "green-text" : ""}>Link</span>{role === "admin" && <small>Admin</small>}</span>
          {role === "operator" && !minimal && <span className="badge subtle">B2B</span>}
        </Link>
        {role && !minimal && (
          <nav className={`workspace-nav nav-${role}`} aria-label={`${role} workspace`}>
            {navigation[role].map(([label, href]) => (
              <Link key={href} aria-current={href === active ? "page" : undefined} href={href}>{label}</Link>
            ))}
          </nav>
        )}
        {account && (
          <div className="workspace-account">
            {vehicle && <Link className="paired-vehicle" href="/driver/vehicles">
              <span>{vehicle.make} {vehicle.model}</span>
              <small>{vehicle.registration_number}</small>
              <span className="badge green">{vehicle.connector_type}</span>
            </Link>}
            {role && !minimal && <Link className="workspace-notification" href="/account/notifications" aria-label="Notifications" title="Notifications">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src="/design/profile/notification-bell.svg" alt="" />
            </Link>}
            <Link className="profile-chip" title="Open account profile" href={`/${account.role}/profile`}>
              <span className="initial">{account.display_name.charAt(0).toUpperCase()}</span>
              {account.display_name.split(" ")[0]}
            </Link>
            {role && !minimal && <details className="workspace-menu">
              <summary>More</summary>
              <nav aria-label="More workspace pages">
                {moreNavigation[role].map(([label, href]) => <Link key={href} href={href}>{label}</Link>)}
                <Link href="/account/notifications">Notifications</Link>
              </nav>
            </details>}
            <form action={signOut}><button className="quiet-button" type="submit">Sign out</button></form>
          </div>
        )}
      </div>
    </header>
  );
}
