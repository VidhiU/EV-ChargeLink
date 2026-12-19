import Link from "next/link";
import { redirect } from "next/navigation";
import { getSession } from "@/lib/api";
import { isRole, roles } from "@/lib/contracts";
import { SignInForm } from "./sign-in-form";
import { WorkspaceHeader } from "./workspace-header";

export default async function SignInPage({ searchParams }: {
  searchParams: Promise<{ role?: string }>;
}) {
  const session = await getSession();
  if (session) redirect(`/${session.account.role}`);
  const { role: requestedRole } = await searchParams;
  const role = isRole(requestedRole) ? requestedRole : "driver";

  return (
    <>
    <WorkspaceHeader />
    <main className="sign-in-page">
      <section className="sign-in-panel" aria-labelledby="sign-in-heading">
        <h1 id="sign-in-heading">Sign in</h1>
        <nav className="role-tabs" aria-label="Choose your workspace">
          {Object.entries(roles).map(([key, value]) => (
            <Link href={`/?role=${key}`} key={key} aria-current={key === role ? "page" : undefined}>
              {value.label}
            </Link>
          ))}
        </nav>
        <SignInForm key={role} role={role} demo={process.env.SHOW_DEMO_ACCOUNTS === "true"} />
        {role === "driver" && <p className="location-actions">New to ChargeLink? <Link href="/driver/signup">Create a driver account</Link></p>}
        {role === "operator" && process.env.SHOW_DEMO_ACCOUNTS === "true" &&
          <p className="location-actions"><Link href="/operator/signup">Create a demo operator account</Link></p>}
      </section>
    </main>
    </>
  );
}
