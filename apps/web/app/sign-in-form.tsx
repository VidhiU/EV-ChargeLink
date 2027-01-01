"use client";

import Link from "next/link";
import { useActionState, useState } from "react";
import type { FormEvent } from "react";
import { driverSignup, passwordSignIn } from "./actions";
import { browserFieldError, formInputError } from "@/lib/form-validation";
import type { Role } from "@/lib/contracts";

function Feedback({ message }: { message?: string }) {
  return message ? <p className="form-error" role="alert">{message}</p> : null;
}

export function SignInForm({ role }: { role: Role }) {
  const [state, action, pending] = useActionState(passwordSignIn, {});
  const [email, setEmail] = useState("");
  const [inputError, setInputError] = useState("");
  return <form className="sign-in-form" action={action} onInput={() => setInputError("")}
    onInvalid={(event) => setInputError(browserFieldError(event.target))}>
    <input type="hidden" name="role" value={role} />
    <label htmlFor="email">Email</label>
    <input id="email" name="email" type="email" autoComplete="username" maxLength={254}
      value={email} onChange={(event) => setEmail(event.target.value)} required />
    <label htmlFor="password">Password</label>
    <input id="password" name="password" type="password" autoComplete="current-password" maxLength={256} required />
    <Feedback message={inputError || state.error} />
    <Link className="field-hint" href={`/account/forgot-password?role=${role}`}>Forgot password?</Link>
    <button className="primary" type="submit" disabled={pending}>
      {pending ? "Signing in…" : "Sign in"}
    </button>
  </form>;
}

export function DriverRegistrationForm() {
  const [state, action, pending] = useActionState(driverSignup, {});
  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [inputError, setInputError] = useState("");

  function validateSignup(event: FormEvent<HTMLFormElement>) {
    const error = formInputError(event.currentTarget, (event.nativeEvent as SubmitEvent).submitter);
    if (error) event.preventDefault();
    setInputError(error ?? "");
  }

  return <form className="sign-in-form" action={action} onSubmit={validateSignup} onInput={() => setInputError("")}
    onInvalid={(event) => setInputError(browserFieldError(event.target))}>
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
    <Feedback message={inputError || state.error} />
    <button className="primary" type="submit" disabled={pending}>{pending ? "Signing up…" : "Sign up as Driver"}</button>
  </form>;
}
