import Link from "next/link";
import { discardStationRevisionDraft, submitListingChange } from "@/app/booking-actions";
import { WorkflowForm } from "@/app/workflow-form";
import { api, ApiError } from "@/lib/api";
import { istDate, istTime } from "@/lib/booking-ui";
import type { Schema, Station } from "@/lib/contracts";
import { StationFields } from "./listing-fields";

export async function StationRevisions({ station, draftId, token, offerProof, awaitingReview }: {
  station: Station; draftId?: string; token: string; offerProof: boolean; awaitingReview: boolean;
}) {
  const path = `/operator/stations/${station.id}`;
  const endpoint = `/api/v1/operator/stations/${station.id}/revision-drafts` as const;
  const drafts = await api<Schema["StationRevisionDraftSummary"][]>(endpoint, {}, token);
  let draft: Schema["StationRevisionDraftView"] | undefined;
  let draftError: string | undefined;
  if (draftId) {
    try {
      draft = await api(`${endpoint}/${encodeURIComponent(draftId)}`, {}, token);
    } catch (error) {
      if (!(error instanceof ApiError) || ![404, 422].includes(error.status)) throw error;
      draftError = "This station change draft is no longer available.";
    }
  }
  const stale = Boolean(draft && draft.base_revision_id !== station.revision_id);

  return <section className="stack-list" id="station-revision-drafts">
    {drafts.length > 0 && <div className="surface roomy stack-list">
      <h2>Saved station change drafts</h2>
      <ul className="stack-list">{drafts.map((item) => <li className="card-heading" key={item.id}>
        <span>{item.name || "Untitled station draft"} · Saved {istDate(item.updated_at)} · {istTime(item.updated_at)} IST</span>
        <div className="inline-form">
          <Link className="outline-button" href={`${path}?station_draft=${item.id}#station-changes`}>Resume draft</Link>
          <details className="draft-discard"><summary>Discard</summary>
            <WorkflowForm action={discardStationRevisionDraft}>
              <input type="hidden" name="station_id" value={station.id} />
              <input type="hidden" name="station_draft_id" value={item.id} />
              <input type="hidden" name="draft_version" value={item.version} />
              <button className="outline-button" type="submit">Discard draft</button>
            </WorkflowForm>
          </details>
        </div>
      </li>)}</ul>
    </div>}
    {draftError && <p className="form-error" role="alert">{draftError}</p>}
    {(!awaitingReview || draft) && <details id="station-changes" className="surface roomy edit-panel" open={draftId ? true : undefined}>
      <summary>{draft ? "Resume station change draft" : station.approval_status === "rejected" ? "Revise and resubmit station" : "Submit station changes"}</summary>
      {stale && <p className="form-error">This draft is based on an earlier revision. Start a new draft from the current station to submit changes.</p>}
      {awaitingReview && <p className="muted">Submit station changes after the current review finishes.</p>}
      {draft && !awaitingReview && <Link className="outline-button" href={`${path}#station-changes`}>Start from current station</Link>}
      <WorkflowForm action={submitListingChange} key={draft ? `${draft.id}-${draft.version}` : "new"}>
        <input type="hidden" name="station_id" value={station.id} />
        <input type="hidden" name="kind" value="station" />
        <input type="hidden" name="base_revision_id" value={draft?.base_revision_id ?? station.revision_id} />
        {draft && <>
          <input type="hidden" name="station_draft_id" value={draft.id} />
          <input type="hidden" name="draft_version" value={draft.version} />
        </>}
        <StationFields station={station} draft={draft?.station} offerProof={offerProof} basePhotos={draft?.base_photos} removedPhotoSlots={draft?.remove_photo_slots} />
        <div className="inline-form">
          <button className="outline-button" type="submit" name="intent" value="draft" formNoValidate>Save station change draft</button>
          <button className="green-button" type="submit" name="intent" value="submit" disabled={stale || awaitingReview}>Submit station for review</button>
        </div>
      </WorkflowForm>
    </details>}
  </section>;
}
