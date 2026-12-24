import Link from "next/link";
import { EmailLinkForm } from "../email-link-form";
import { WorkspaceHeader } from "@/app/workspace-header";

export const metadata = { title: "Reset password", referrer: "no-referrer" as const };

export default function ResetPassword() {
  return <><WorkspaceHeader /><main className="sign-in-page">
    <section className="sign-in-panel" aria-labelledby="reset-heading">
      <h1 id="reset-heading">Choose a new password</h1>
      <p className="signup-intro">Use at least 12 characters. Resetting your password signs out all previous sessions.</p>
      <EmailLinkForm mode="reset" />
      <p className="location-actions"><Link href="/account/forgot-password">Request another reset link</Link></p>
    </section>
  </main></>;
}
