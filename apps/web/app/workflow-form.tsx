"use client";

import { startTransition, useActionState, useEffect, useRef, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { sampleFileError } from "@/lib/uploads";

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
  const [fileError, setFileError] = useState("");
  const form = useRef<HTMLFormElement>(null);

  useEffect(() => {
    if (resetOnSuccess && state.notice && !pending) form.current?.reset();
  }, [resetOnSuccess, state.notice, pending]);

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget, (event.nativeEvent as SubmitEvent).submitter);
    const error = sampleFileError(data);
    if (error) {
      setFileError(error);
      return;
    }
    setFileError("");
    startTransition(() => submit(data));
  }

  return (
    <form ref={form} id={id} className={className ?? "workflow-form"} action={submit} onSubmit={onSubmit}>
      <fieldset disabled={pending} className="form-fields">
        {children}
      </fieldset>
      {pending && <p className="muted" role="status">Saving…</p>}
      {!pending && !fileError && state.notice && <p className="green-text" role="status">{state.notice}</p>}
      {(fileError || state.error) && <p className="form-error" role="alert">{fileError || state.error}</p>}
    </form>
  );
}
