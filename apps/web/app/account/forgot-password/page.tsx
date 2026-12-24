import Link from "next/link";
import { api } from "@/lib/api";
import { isRole, roles } from "@/lib/contracts";
import { requestPasswordReset } from "@/app/actions";
import { WorkflowForm } from "@/app/workflow-form";
import { WorkspaceHeader } from "@/app/workspace-header";

export default async function ForgotPassword({ searchParams }: { searchParams: Promise<{ role?: string }> }) {
  const { role: requestedRole } = await searchParams;
  const role = isRole(requestedRole) ? requestedRole : "driver";
  const configuration = await api<{ enabled: boolean }>("/api/v1/auth/email/configuration");
  return <><WorkspaceHeader />
    <main className="sign-in-page">
      <section className="sign-in-panel" aria-labelledby="forgot-heading">
        <h1 id="forgot-heading">Reset your password</h1>
        <p className="signup-intro">Request a single-use reset link for your registered email.</p>
        {configuration.enabled ? <WorkflowForm action={requestPasswordReset}>
          <label className="field-label">Account type<select className="field" name="role" defaultValue={role}>
            {Object.entries(roles).map(([key, entry]) => <option key={key} value={key}>{entry.label}</option>)}
          </select></label>
          <label className="field-label">Registered email<input className="field" name="email" type="email" autoComplete="email" maxLength={254} required /></label>
          <button type="submit" className="green-button">Send reset link</button>
        </WorkflowForm> : <p className="tinted-panel" role="status">Account email delivery is currently unavailable.</p>}
        <p className="location-actions"><Link href={`/?role=${role}`}>Back to sign in</Link></p>
      </section>
    </main>
  </>;
}
