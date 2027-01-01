import { displayCopy } from "@/lib/display-copy";
import Link from "next/link";
import { notFound } from "next/navigation";
import { api, ApiError, requireWorkspace } from "@/lib/api";
import { istDate, istDay, istRange, query, rupees, titleCase } from "@/lib/booking-ui";
import type { Schema, Station } from "@/lib/contracts";
import { searchValue, type HistorySearch } from "@/app/booking-history-filters";
import { Empty, Status } from "@/app/operations-ui";
import { ComplaintHistory } from "@/app/complaint-history";
import { WorkflowForm } from "@/app/workflow-form";
import { WorkspaceHeader } from "@/app/workspace-header";
import { operatorTool } from "@/app/operations-actions";
import { ChargerAdditions } from "../../charger-additions";
import { ChargerRevisions, loadChargerRevisionDrafts } from "../../charger-revisions";
import { StationRevisions } from "../../station-revisions";
import { ReviewList } from "../../review-list";
import { EvidenceDocuments, TechnicalChecks } from "@/app/evidence-ui";
import { GalleryPreviews } from "@/app/gallery-photos";

const awaiting = new Set(["submitted", "under_review", "resubmitted"]);

export default async function OperatorStationDetails({ params, searchParams }: {
  params: Promise<{ stationId: string }>;
  searchParams: Promise<HistorySearch>;
}) {
  const { account, token } = await requireWorkspace("operator");
  const { stationId } = await params;
  const search = await searchParams;
  const requested = searchValue(search.view);
  const view = requested === "complaints" || requested === "reviews" || requested === "evidence" ? requested : "availability";
  const stations = await api<Station[]>("/api/v1/operator/stations", {}, token);
  const station = stations.find((item) => item.id === stationId);
  if (!station) notFound();
  const path = `/operator/stations/${station.id}`;
  const tabs = [
    { label: "Availability", view: "availability", href: path },
    { label: "Complaints", view: "complaints", href: `${path}?view=complaints` },
    { label: "Reviews", view: "reviews", href: `${path}?view=reviews` },
    { label: "Verification evidence", view: "evidence", href: `${path}?view=evidence` },
  ];

  let content: React.ReactNode;
  if (view === "complaints") {
    content = <section className="stack-list"><h2>Station complaints</h2>
      <ComplaintHistory role="operator" token={token} search={search} path={path} stationId={station.id} stationView />
    </section>;
  } else if (view === "reviews") {
    const report = await api<Schema["OperatorStationReviews"]>(`/api/v1/operator/stations/${station.id}/reviews`, {}, token);
    content = <section className="stack-list">
      <h2>Station reviews</h2>
      {report.review_count ? <div className="surface roomy">
        <p>Average rating <strong>{report.average_rating?.toFixed(1)} / 5</strong> · {report.review_count} {report.review_count === 1 ? "review" : "reviews"}</p>
        <ReviewList reviews={report.reviews} />
      </div> : <Empty>There are no reviews for this station yet.</Empty>}
    </section>;
  } else if (view === "evidence") {
    const evidence = await api<Schema["ListingEvidence"][]>(`/api/v1/operator/stations/${station.id}/evidence`, {}, token);
    content = <section className="stack-list"><h2>Verification evidence</h2>
      <Link className="outline-button" href="/operator/documents">Manage operator documents</Link>
      {!evidence.length && <Empty>No submissions to display.</Empty>}
      <ul className="stack-list">{evidence.map((entry) => <li className="surface roomy stack-list" key={entry.id}>
        <div className="card-heading"><h3>{entry.name} · {titleCase(entry.target)}</h3><Status status={entry.status} /></div>
        <p className="muted">Submitted {istDate(entry.submitted_at)}{entry.verification_outcome && ` · Verification ${titleCase(entry.verification_outcome)}`}</p>
        {Boolean(entry.findings?.length) && <ul className="activity-list">{entry.findings?.map((finding, index) => <li key={index}>{displayCopy(finding)}</li>)}</ul>}
        {entry.target === "station" && <div><h4>Driver gallery for this revision</h4>
          {entry.photos?.length ? <GalleryPreviews photos={entry.photos} /> : <p className="muted">No photos.</p>}
        </div>}
        <TechnicalChecks checks={entry.technical_checks} />
        <EvidenceDocuments documents={entry.documents} operatorDocuments={entry.operator_documents} required={entry.required_documents} checks={entry.checks} />
      </li>)}</ul>
    </section>;
  } else {
    content = <StationAvailability station={station} day={searchValue(search.day)} chargerDraftId={searchValue(search.charger_draft)}
      stationDraftId={searchValue(search.station_draft)} chargerEditDraftId={searchValue(search.charger_edit_draft)}
      editChargerId={searchValue(search.edit_charger)} token={token} />;
  }

  return <>
    <WorkspaceHeader account={account} active="/operator" />
    <main className="flow-page standard-width">
      <Link className="breadcrumb" href="/operator">← My Stations</Link>
      <div className="flow-heading"><div><h1>{station.name}</h1><p className="muted">{station.address}</p></div>
        <div className="inline-form">
          <span className={`badge ${station.approval_status === "approved" ? "green" : "subtle"}`}>{titleCase(station.approval_status)}</span>
          {station.approval_status === "approved" && <span className="badge green">{station.approval_actor === "ai" ? "AI verified" : "Admin verified"}</span>}
          <span className="badge subtle">{titleCase(station.availability_status)}</span>
        </div>
      </div>
      <div className="stack-list">
        <nav className="inline-form" aria-label="Station dashboard">
          {tabs.map((tab) => <Link key={tab.view} href={tab.href} className={view === tab.view ? "green-button" : "outline-button"}
            aria-current={view === tab.view ? "page" : undefined}>{tab.label}</Link>)}
          <Link className="outline-button" href={`/operator/bookings?station_id=${station.id}`}>View session history</Link>
        </nav>
        {content}
      </div>
    </main>
  </>;
}

async function StationAvailability({ station, day, chargerDraftId, stationDraftId, chargerEditDraftId, editChargerId, token }: {
  station: Station; day?: string; chargerDraftId?: string; stationDraftId?: string; chargerEditDraftId?: string; editChargerId?: string; token: string;
}) {
  const today = istDay();
  const date = day || today;
  let availability: Record<string, Schema["OperatorSlotView"][]> = {};
  let dateError: string | undefined;
  try {
    availability = await api(`/api/v1/operator/stations/${station.id}/availability${query({ day: date })}`, {}, token);
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 422) throw error;
    dateError = error.message;
  }
  const chargerRevisions = await loadChargerRevisionDrafts(station.id, chargerEditDraftId, token);
  const demo = process.env.SHOW_DEMO_ACCOUNTS === "true";
  return (
    <div className="stack-list">
      {["active", "paused"].includes(station.availability_status) && <WorkflowForm action={operatorTool}>
        <input type="hidden" name="id" value={station.id} /><input type="hidden" name="action" value="station-state" />
        <input type="hidden" name="status" value={station.availability_status === "active" ? "paused" : "active"} />
        <button className="outline-button">{station.availability_status === "active" ? "Pause station" : "Resume station"}</button>
      </WorkflowForm>}
      {station.approval_status === "rejected" && <p className="surface roomy form-error">{displayCopy(station.approval_reason ?? "")}</p>}
      <StationRevisions station={station} draftId={stationDraftId} token={token} offerProof={demo} awaitingReview={awaiting.has(station.approval_status)} />
      <section className="surface roomy">
        <div className="flow-heading"><h2>Availability timeline</h2>
          <form className="inline-form"><label htmlFor="timeline-day">Date (IST)</label><input id="timeline-day" className="field" type="date" name="day" defaultValue={date} required />
            <button className="outline-button" type="submit">Show day</button>
            {date !== today && <Link className="outline-button" href={`/operator/stations/${station.id}`}>Today</Link>}
          </form>
        </div>
        {dateError && <p className="form-error" role="alert">{dateError}</p>}
        {chargerEditDraftId && !chargerRevisions.draft && <p className="form-error" role="alert">This charger change draft is no longer available.</p>}
        {!station.chargers.length && <p className="muted">Add a charger to see its daily availability.</p>}
        <ul className="stack-list">
          {station.chargers.map((charger, index) => <li className="operator-bay" id={`charger-${charger.id}`} key={charger.id}>
            <div className="card-heading"><h3>Charger {index + 1} · {charger.connector_type} · {charger.charger_type} · {Number(charger.power_kw)} kW</h3>
              <div className="inline-form">
                <span className={`badge ${charger.approval_status === "approved" ? "green" : "subtle"}`}>{titleCase(charger.approval_status)}</span>
                <span className="badge subtle">{titleCase(charger.availability_status)}</span>
              </div></div>
            <p className="muted">{rupees(charger.price_per_hour_paise)} per hour</p>
            {charger.approval_status === "rejected" && <p className="form-error">{displayCopy(charger.approval_reason ?? "")}</p>}
            {availability[charger.id] && <ol className="timeline" aria-label={`Charger ${index + 1} hourly availability`}>
              {availability[charger.id].map((slot) => <li className={`tile-${slot.status}`} key={slot.starts_at}>
                {istRange(slot.starts_at, slot.ends_at)}<strong>{titleCase(slot.status)}</strong>
              </li>)}
            </ol>}
            {["active", "paused"].includes(charger.availability_status) && <WorkflowForm action={operatorTool}>
              <input type="hidden" name="id" value={charger.id} /><input type="hidden" name="action" value="charger-state" />
              <input type="hidden" name="status" value={charger.availability_status === "active" ? "paused" : "active"} />
              <button className="outline-button">{charger.availability_status === "active" ? "Pause charger" : "Resume charger"}</button>
            </WorkflowForm>}
            <ChargerRevisions stationId={station.id} charger={charger} startEdit={editChargerId === charger.id} offerProof={demo}
              awaitingReview={awaiting.has(charger.approval_status)} drafts={chargerRevisions.drafts.filter((item) => item.charger_id === charger.id)}
              draft={chargerRevisions.draft?.charger_id === charger.id ? chargerRevisions.draft : undefined} />
            {!awaiting.has(charger.approval_status) && <details className="edit-panel">
              <summary>Retire charger</summary>
              <WorkflowForm action={operatorTool}>
                <input type="hidden" name="id" value={charger.id} /><input type="hidden" name="action" value="retire-charger" />
                <p className="muted">Retirement permanently removes this charger from availability, expires unpaid holds and preserves its session history. Finish or cancel confirmed bookings first.</p>
                <label className="field-label">Reason<textarea name="reason" className="field" maxLength={600} required /></label>
                <label className="checkbox-label"><input type="checkbox" required /> I confirm permanent retirement of this charger.</label>
                <button className="outline-button" type="submit">Retire permanently</button>
              </WorkflowForm>
            </details>}
          </li>)}
        </ul>
      </section>
      {Boolean(station.retired_chargers?.length) && <details className="surface roomy edit-panel">
        <summary>Retired chargers ({station.retired_chargers?.length})</summary>
        <ul className="activity-list">{station.retired_chargers?.map((charger) => <li key={charger.id}>
          <div className="card-heading"><strong>{charger.connector_type} · {charger.charger_type} · {Number(charger.power_kw)} kW</strong><Status status="archived" /></div>
          {charger.archived_at && <p className="muted">Retired {istDate(charger.archived_at)}</p>}
          <Link className="outline-button" href={`/operator/bookings${query({ station_id: station.id, charger_id: charger.id })}`}>View session history</Link>
        </li>)}</ul>
      </details>}
      <ChargerAdditions stationId={station.id} draftId={chargerDraftId} token={token} offerProof={demo} />
    </div>
  );
}
