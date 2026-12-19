import Link from "next/link";
import { redirect } from "next/navigation";
import { getSession } from "@/lib/api";
import { DriverRegistrationForm } from "@/app/sign-in-form";
import { WorkspaceHeader } from "@/app/workspace-header";

export default async function DriverSignup() {
  const session = await getSession();
  if (session) redirect(`/${session.account.role}`);

  return <><WorkspaceHeader />
    <main className="sign-in-page">
      <section className="sign-in-panel" aria-labelledby="signup-heading">
        <h1 id="signup-heading">Create your account</h1>
        <p className="signup-intro">Register as a driver using your email address.</p>
        <DriverRegistrationForm />
        <p className="location-actions">Already have an account? <Link href="/?role=driver">Sign in</Link></p>
      </section>
    </main>
  </>;
}
