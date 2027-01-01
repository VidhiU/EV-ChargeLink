import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { operatorPhonePattern } from "@/lib/form-validation";
import { getSession } from "@/lib/api";
import { demoOperatorSignup } from "@/app/actions";
import { WorkflowForm } from "@/app/workflow-form";
import { WorkspaceHeader } from "@/app/workspace-header";
import { PayoutDestinationField } from "../profile-fields";

export default async function OperatorSignup() {
  const session = await getSession();
  if (process.env.SHOW_DEMO_ACCOUNTS !== "true") notFound();
  if (session) redirect(`/${session.account.role}`);
  return <><WorkspaceHeader /><main className="flow-page onboarding-width">
    <section className="surface roomy">
      <h1>Sign up as Operator</h1>
      <WorkflowForm action={demoOperatorSignup}>
        <label className="field-label">Contact name<input className="field" name="display_name" maxLength={120} required /></label>
        <label className="field-label">Business or host name<input className="field" name="company" maxLength={120} required /></label>
        <label className="field-label">Operator type<select className="field" name="operator_type">
          <option value="authorized">Authorized company</option><option value="private">Private host</option>
        </select></label>
        <label className="field-label">Contact number<input className="field" type="tel" name="phone" placeholder="+919000001001"
          autoComplete="tel" maxLength={13} pattern={operatorPhonePattern}
          title="Enter +919000001 followed by three digits." required /></label>
        <p className="field-hint">Use +919000001 followed by three digits unique to your account.</p>
        <label className="field-label">Email address<input className="field" type="email" name="email" placeholder="you@example.test" autoComplete="email" maxLength={254}
          pattern=".+[.]test" title="Enter an email address ending in .test." required /></label>
        <label className="field-label">Password<input className="field" type="password" name="password" minLength={12}
          maxLength={256} autoComplete="new-password" required /></label>
        <PayoutDestinationField />
        <button className="green-button">Sign up as Operator</button>
      </WorkflowForm>
      <Link className="breadcrumb back-link" href="/?role=operator">Back to sign in</Link>
    </section>
  </main></>;
}
