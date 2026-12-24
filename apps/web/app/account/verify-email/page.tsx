import { EmailLinkForm } from "../email-link-form";
import { WorkspaceHeader } from "@/app/workspace-header";

export const metadata = { title: "Verify email", referrer: "no-referrer" as const };

export default function VerifyEmail() {
  return <><WorkspaceHeader /><main className="sign-in-page">
    <section className="sign-in-panel" aria-labelledby="verify-heading">
      <h1 id="verify-heading">Verify your email</h1>
      <p className="signup-intro">Confirm that you have access to your registered email address.</p>
      <EmailLinkForm mode="verify" />
    </section>
  </main></>;
}
