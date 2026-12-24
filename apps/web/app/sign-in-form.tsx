"use client";

import Link from "next/link";
import { useActionState, useState } from "react";
import type { FormEvent } from "react";
import { driverSignup, passwordSignIn } from "./actions";
import type { Role } from "@/lib/contracts";

function Feedback({ message }: { message?: string }) {
  return message ? <p className="form-error" role="alert">{message}</p> : null;
}

export function SignInForm({ role, demo }: { role: Role; demo: boolean }) {
  const [state, action, pending] = useActionState(passwordSignIn, {});
  const [email, setEmail] = useState("");
  return <>
    <form className="sign-in-form" action={action}>
      <input type="hidden" name="role" value={role} />
      <label htmlFor="email">Email</label>
      <input id="email" name="email" type="email" autoComplete="username" maxLength={254}
        value={email} onChange={(event) => setEmail(event.target.value)} required />
      <label htmlFor="password">Password</label>
      <input id="password" name="password" type="password" autoComplete="current-password" maxLength={256} required />
      <Feedback message={state.error} />
      <Link className="field-hint" href={`/account/forgot-password?role=${role}`}>Forgot password?</Link>
      <button className="primary" type="submit" disabled={pending}>
        {pending ? "Signing in…" : "Sign in"}
      </button>
    </form>
    {demo && <aside className="demo-sign-in" aria-label="Demo login credentials">
      <strong>Try a demo account</strong>
      <p className="field-hint">Email is <code>{role}@chargelink.test</code><br />Password is <code>{role}-demo-only</code></p>
    </aside>}
  </>;
}

export function DriverRegistrationForm() {
  const [state, action, pending] = useActionState(driverSignup, {});
  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [confirmationError, setConfirmationError] = useState<string>();

  function validateConfirmation(event: FormEvent<HTMLFormElement>) {
    const fields = new FormData(event.currentTarget);
    if (fields.get("password") !== fields.get("confirm_password")) {
      event.preventDefault();
      setConfirmationError("Passwords must match.");
      return;
    }
    setConfirmationError(undefined);
  }

  return <form className="sign-in-form" action={action} onSubmit={validateConfirmation}>
    <label htmlFor="display-name">Full name</label>
    <input id="display-name" name="display_name" autoComplete="name" maxLength={120}
      value={displayName} onChange={(event) => setDisplayName(event.target.value)} required />
    <label htmlFor="signup-email">Email</label>
    <input id="signup-email" name="email" type="email" autoComplete="email" maxLength={254}
      value={email} onChange={(event) => setEmail(event.target.value)} required />
    <label htmlFor="signup-password">Password</label>
    <input id="signup-password" name="password" type="password" autoComplete="new-password" minLength={12} maxLength={256} required />
    <p className="field-hint">Use at least 12 characters.</p>
    <label htmlFor="confirm-password">Confirm password</label>
    <input id="confirm-password" name="confirm_password" type="password" autoComplete="new-password" minLength={12} maxLength={256} required />
    <Feedback message={confirmationError ?? state.error} />
    <button className="primary" type="submit" disabled={pending}>{pending ? "Creating account…" : "Create account"}</button>
  </form>;
}
