import Link from "next/link";
import { discardChargerRevisionDraft, submitListingChange } from "@/app/booking-actions";
import { WorkflowForm } from "@/app/workflow-form";
import { api, ApiError } from "@/lib/api";
import { istDate, istTime } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";
import { ChargerFields } from "./charger-fields";

export async function loadChargerRevisionDrafts(stationId: string, draftId: string | undefined, token: string) {
  const path = `/api/v1/operator/stations/${stationId}` as const;
  const drafts = await api<Schema["ChargerRevisionDraftSummary"][]>(`${path}/charger-revision-drafts`, {}, token);
  const selected = drafts.find((item) => item.id === draftId);
  let draft: Schema["ChargerRevisionDraftView"] | undefined;
  if (selected) {
    try {
      draft = await api(`${path}/chargers/${selected.charger_id}/revision-drafts/${selected.id}`, {}, token);
    } catch (error) {
      if (!(error instanceof ApiError) || error.status !== 404) throw error;
    }
  }
  return { drafts, draft };
}

export function ChargerRevisions({ stationId, charger, drafts, draft, startEdit, offerProof, awaitingReview }: {
  stationId: string;
  charger: Schema["ChargerSummary"];
  drafts: Schema["ChargerRevisionDraftSummary"][];
  draft?: Schema["ChargerRevisionDraftView"];
  startEdit: boolean;
  offerProof: boolean;
  awaitingReview: boolean;
}) {
  const path = `/operator/stations/${stationId}`;
  const anchor = `#charger-${charger.id}`;
  const stale = Boolean(draft && draft.base_revision_id !== charger.revision_id);
  return <>
    {drafts.length > 0 && <div className="stack-list">
      <h4>Saved charger change drafts</h4>
      <ul className="stack-list">{drafts.map((item) => <li className="card-heading" key={item.id}>
        <span>Saved {istDate(item.updated_at)} · {istTime(item.updated_at)} IST</span>
        <div className="inline-form">
          <Link className="outline-button" href={`${path}?charger_edit_draft=${item.id}${anchor}`}>Resume draft</Link>
          <details className="draft-discard"><summary>Discard</summary>
            <WorkflowForm action={discardChargerRevisionDraft}>
              <input type="hidden" name="station_id" value={stationId} />
              <input type="hidden" name="charger_id" value={charger.id} />
              <input type="hidden" name="charger_revision_draft_id" value={item.id} />
              <input type="hidden" name="draft_version" value={item.version} />
              <button className="outline-button" type="submit">Discard draft</button>
            </WorkflowForm>
          </details>
        </div>
      </li>)}</ul>
    </div>}
    {(!awaitingReview || draft) && <details className="edit-panel" open={draft || startEdit ? true : undefined}>
      <summary>{draft ? "Resume charger change draft" : charger.approval_status === "rejected" ? "Revise and resubmit charger" : "Submit charger changes"}</summary>
      {stale && <p className="form-error">This draft is based on an earlier revision. Start from the current charger to submit changes.</p>}
      {awaitingReview && <p className="muted">Submit charger changes after the current review finishes.</p>}
      {draft && !awaitingReview && <Link className="outline-button" href={`${path}?edit_charger=${charger.id}${anchor}`}>Start from current charger</Link>}
      <WorkflowForm action={submitListingChange} key={draft ? `${draft.id}-${draft.version}` : "new"}>
        <input type="hidden" name="station_id" value={stationId} />
        <input type="hidden" name="charger_id" value={charger.id} />
        <input type="hidden" name="kind" value="charger" />
        <input type="hidden" name="base_revision_id" value={draft?.base_revision_id ?? charger.revision_id} />
        {draft && <>
          <input type="hidden" name="charger_revision_draft_id" value={draft.id} />
          <input type="hidden" name="draft_version" value={draft.version} />
        </>}
        <ChargerFields charger={charger} draft={draft?.charger} offerProof={offerProof} />
        <div className="inline-form">
          <button className="outline-button" type="submit" name="intent" value="draft" formNoValidate>Save charger change draft</button>
          <button className="green-button" type="submit" name="intent" value="submit" disabled={stale || awaitingReview}>Submit charger for review</button>
        </div>
      </WorkflowForm>
    </details>}
  </>;
}
