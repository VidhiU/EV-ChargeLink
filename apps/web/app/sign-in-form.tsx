"use client";

import { useActionState, useState } from "react";
import { passwordSignIn, startDriverSignIn, verifyDriverSignIn } from "./actions";
import type { Role } from "@/lib/contracts";

function Feedback({ message }: { message?: string }) {
  return message ? <p className="form-error" role="alert">{message}</p> : null;
}

function VerifyForm({ challengeId, demo, reset }: {
  challengeId: string;
  demo: boolean;
  reset: () => void;
}) {
  const [state, action, pending] = useActionState(verifyDriverSignIn, {});
  return (
    <form className="sign-in-form" action={action}>
      <input type="hidden" name="challengeId" value={challengeId} />
      <label htmlFor="code">Six-digit code</label>
      <input id="code" name="code" autoComplete="one-time-code" inputMode="numeric" pattern="[0-9]{6}" required />
      {demo && <p className="field-hint">Local demo code is <code>424242</code>.</p>}
      <Feedback message={state.error} />
      <button className="primary" type="submit" disabled={pending}>
        {pending ? "Verifying…" : "Verify and sign in"}
      </button>
      <button className="text-button" type="button" onClick={reset}>Use a different number</button>
    </form>
  );
}

function DriverForm({ demo, reset }: { demo: boolean; reset: () => void }) {
  const [state, action, pending] = useActionState(startDriverSignIn, {});
  if (state.challengeId) return <VerifyForm challengeId={state.challengeId} demo={demo} reset={reset} />;

  return (
    <form className="sign-in-form" action={action}>
      <label htmlFor="phone">Phone number</label>
      <input id="phone" name="phone" type="tel" autoComplete="tel" placeholder="+91" required />
      {demo && <p className="field-hint">Demo number is <code>+919000000001</code>.</p>}
      <Feedback message={state.error} />
      <button className="primary" type="submit" disabled={pending}>
        {pending ? "Requesting code…" : "Continue"}
      </button>
    </form>
  );
}

function PasswordForm({ role, demo }: { role: Exclude<Role, "driver">; demo: boolean }) {
  const [state, action, pending] = useActionState(passwordSignIn, {});
  return (
    <form className="sign-in-form" action={action}>
      <input type="hidden" name="role" value={role} />
      <label htmlFor="email">Email</label>
      <input id="email" name="email" type="email" autoComplete="username" required />
      <label htmlFor="password">Password</label>
      <input id="password" name="password" type="password" autoComplete="current-password" required />
      {demo && (
        <p className="field-hint">
          Demo email is <code>{role}@chargelink.test</code>.<br />
          Demo password is <code>{role}-demo-only</code>.
        </p>
      )}
      <Feedback message={state.error} />
      <button className="primary" type="submit" disabled={pending}>
        {pending ? "Signing in…" : "Sign in"}
      </button>
    </form>
  );
}

export function SignInForm({ role, demo }: { role: Role; demo: boolean }) {
  const [driverForm, setDriverForm] = useState(0);
  return role === "driver"
    ? <DriverForm key={driverForm} demo={demo} reset={() => setDriverForm((previous) => previous + 1)} />
    : <PasswordForm key={role} role={role} demo={demo} />;
}
