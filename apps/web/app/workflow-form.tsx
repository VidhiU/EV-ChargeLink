"use client";

import { startTransition, useActionState, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { sampleFileLimit, sampleFileLimitLabel } from "@/lib/uploads";

export type FormState = { error?: string; notice?: string };
export type WorkflowAction = (state: FormState, form: FormData) => Promise<FormState>;

export function WorkflowForm({ action, children, className }: {
  action: WorkflowAction;
  children: ReactNode;
  className?: string;
}) {
  const [state, submit, pending] = useActionState(action, {});
  const [fileError, setFileError] = useState("");

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget, (event.nativeEvent as SubmitEvent).submitter);
    for (const item of data.values()) {
      if (item instanceof File && item.size > sampleFileLimit) {
        setFileError(`${item.name} exceeds the ${sampleFileLimitLabel} limit. Choose a smaller file.`);
        return;
      }
    }
    setFileError("");
    startTransition(() => submit(data));
  }

  return (
    <form className={className ?? "workflow-form"} action={submit} onSubmit={onSubmit}>
      <fieldset disabled={pending} className="form-fields">
        {children}
      </fieldset>
      {pending && <p className="muted" role="status">Saving…</p>}
      {!pending && !fileError && state.notice && <p className="green-text" role="status">{state.notice}</p>}
      {(fileError || state.error) && <p className="form-error" role="alert">{fileError || state.error}</p>}
    </form>
  );
}
