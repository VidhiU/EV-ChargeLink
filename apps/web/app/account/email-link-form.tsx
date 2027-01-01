"use client";

import Link from "next/link";
import { useActionState, useEffect, useState } from "react";
import { browserFieldError, formInputError } from "@/lib/form-validation";
import { confirmAccountEmail, resetAccountPassword } from "@/app/actions";

export function EmailLinkForm({ mode }: { mode: "verify" | "reset" }) {
  const [inputError, setInputError] = useState("");
  const [token, setToken] = useState<string | null>(null);
  const [state, action, pending] = useActionState(mode === "verify" ? confirmAccountEmail : resetAccountPassword, {});
  useEffect(() => {
    const value = new URLSearchParams(window.location.hash.slice(1)).get("token");
    setToken((current) => current ?? value ?? "");
    if (window.location.hash) window.history.replaceState(window.history.state, "", window.location.pathname);
  }, []);

  if (state.notice) return <div className="stack-list"><p className="green-text" role="status">{state.notice}</p>
    <Link className="green-button" href="/">Continue to ChargeLink</Link></div>;
  if (token === null) return <p className="muted" role="status">Loading your email link…</p>;
  if (!token) return <div className="stack-list"><p className="form-error" role="alert">Open the link from your email to continue.</p>
    <Link href={mode === "reset" ? "/account/forgot-password" : "/"}>{mode === "reset" ? "Request another link" : "Return to ChargeLink"}</Link></div>;

  return <form className="sign-in-form" action={action} onInput={() => setInputError("")}
    onInvalid={(event) => setInputError(browserFieldError(event.target))}
    onSubmit={(event) => {
      const error = formInputError(event.currentTarget, (event.nativeEvent as SubmitEvent).submitter);
      if (error) event.preventDefault();
      setInputError(error ?? "");
    }}>
    <input type="hidden" name="token" value={token} />
    {mode === "reset" && <>
      <label htmlFor="new-password">New password</label>
      <input id="new-password" type="password" name="new_password" autoComplete="new-password" minLength={12} maxLength={256} required />
      <label htmlFor="confirm-password">Confirm new password</label>
      <input id="confirm-password" type="password" name="confirm_password" autoComplete="new-password" minLength={12} maxLength={256} required />
    </>}
    {(inputError || state.error) && <p className="form-error" role="alert">{inputError || state.error}</p>}
    <button className="primary" disabled={pending} type="submit">{pending ? "Saving…" : mode === "reset" ? "Reset password" : "Confirm email address"}</button>
  </form>;
}
