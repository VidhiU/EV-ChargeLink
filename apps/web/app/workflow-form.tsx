"use client";

import { startTransition, useActionState, useEffect, useRef, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { sampleFileError } from "@/lib/uploads";
import { browserFieldError, formInputError } from "@/lib/form-validation";

export type FormState = { error?: string; notice?: string };
export type WorkflowAction = (state: FormState, form: FormData) => Promise<FormState>;

export function WorkflowForm({ action, children, className, id, resetOnSuccess = false }: {
  action: WorkflowAction;
  children: ReactNode;
  className?: string;
  id?: string;
  resetOnSuccess?: boolean;
}) {
  const [state, submit, pending] = useActionState(action, {});
  const [inputError, setInputError] = useState("");
  const form = useRef<HTMLFormElement>(null);

  useEffect(() => {
    if (resetOnSuccess && state.notice && !pending) form.current?.reset();
  }, [resetOnSuccess, state.notice, pending]);

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const submitter = (event.nativeEvent as SubmitEvent).submitter;
    const data = new FormData(event.currentTarget, submitter);
    const error = formInputError(event.currentTarget, submitter) ?? sampleFileError(data);
    if (error) {
      setInputError(error);
      return;
    }
    setInputError("");
    startTransition(() => submit(data));
  }

  return (
    <form ref={form} id={id} className={className ?? "workflow-form"} action={submit} onSubmit={onSubmit}
      onInvalid={(event) => setInputError(browserFieldError(event.target))} onInput={() => setInputError("")}>
      <fieldset disabled={pending} className="form-fields">
        {children}
      </fieldset>
      {pending && <p className="muted" role="status">Saving…</p>}
      {!pending && !inputError && state.notice && <p className="green-text" role="status">{state.notice}</p>}
      {(inputError || state.error) && <p className="form-error" role="alert">{inputError || state.error}</p>}
    </form>
  );
}
