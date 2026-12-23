import Link from "next/link";
import { api, ApiError } from "@/lib/api";
import { istDate, istTime } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";
import { discardChargerDraft, submitListingChange } from "@/app/booking-actions";
import { WorkflowForm } from "@/app/workflow-form";
import { ChargerBatchFields } from "./charger-batch-fields";

export async function ChargerAdditions({ stationId, draftId, token, offerProof }: {
  stationId: string; draftId?: string; token: string; offerProof: boolean;
}) {
  const path = `/operator/stations/${stationId}`;
  const endpoint = `/api/v1/operator/stations/${stationId}/charger-drafts` as const;
  const drafts = await api<Schema["ChargerDraftSummary"][]>(endpoint, {}, token);
  let draft: Schema["ChargerDraftView"] | undefined;
  let draftError: string | undefined;
  if (draftId) {
    try {
      draft = await api(`${endpoint}/${encodeURIComponent(draftId)}`, {}, token);
    } catch (error) {
      if (!(error instanceof ApiError) || ![404, 422].includes(error.status)) throw error;
      draftError = "This charger draft is no longer available.";
    }
  }

  return <section className="stack-list" id="charger-drafts">
    {drafts.length > 0 && <div className="surface roomy stack-list">
      <h2>Saved charger drafts</h2>
      <ul className="stack-list">{drafts.map((item) => <li className="card-heading" key={item.id}>
        <span>{item.charger_count} {item.charger_count === 1 ? "charger" : "chargers"} · Saved {istDate(item.updated_at)} · {istTime(item.updated_at)} IST</span>
        <div className="inline-form">
          <Link className="outline-button" href={`${path}?charger_draft=${item.id}#add-chargers`}>Resume draft</Link>
          <details className="draft-discard"><summary>Discard</summary>
            <WorkflowForm action={discardChargerDraft}>
              <input type="hidden" name="station_id" value={stationId} />
              <input type="hidden" name="charger_draft_id" value={item.id} />
              <input type="hidden" name="draft_version" value={item.version} />
              <button className="outline-button" type="submit">Discard draft</button>
            </WorkflowForm>
          </details>
        </div>
      </li>)}</ul>
    </div>}
    {draftError && <p className="form-error" role="alert">{draftError}</p>}
    <details id="add-chargers" className="surface roomy edit-panel" open={draftId ? true : undefined}>
      <summary>{draft ? "Resume charger draft" : "Add chargers"}</summary>
      <WorkflowForm action={submitListingChange} key={draft ? `${draft.id}-${draft.version}` : "new"}>
        <input type="hidden" name="station_id" value={stationId} /><input type="hidden" name="kind" value="charger" />
        {draft && <>
          <input type="hidden" name="charger_draft_id" value={draft.id} />
          <input type="hidden" name="draft_version" value={draft.version} />
        </>}
        <ChargerBatchFields offerProof={offerProof} drafts={draft?.chargers} />
        {offerProof && <p className="muted">Use synthetic files up to 2 MB each and 8 MB total.</p>}
        <div className="inline-form">
          <button className="outline-button" type="submit" name="intent" value="draft" formNoValidate>Save charger draft</button>
          <button className="green-button" type="submit" name="intent" value="submit">Submit chargers for review</button>
        </div>
      </WorkflowForm>
    </details>
  </section>;
}
