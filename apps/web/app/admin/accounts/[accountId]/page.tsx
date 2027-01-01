import { displayCopy } from "@/lib/display-copy";
import Link from "next/link";
import { notFound } from "next/navigation";
import { api, ApiError, requireWorkspace } from "@/lib/api";
import { istDate, istRange, istTime, query, rupees, titleCase } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";
import { adminTool } from "@/app/operations-actions";
import { Empty, OperationsPage, Status } from "@/app/operations-ui";
import { searchValue, type HistorySearch } from "@/app/booking-history-filters";
import { WorkflowForm } from "@/app/workflow-form";
import { listingStates, operatorTypes } from "../operator-labels";
import { documentLabel, ProfileDocumentResult } from "@/app/evidence-ui";
import { GalleryPreviews } from "@/app/gallery-photos";
import { ComplaintPhotos } from "@/app/complaint-photos";

type AdminStation = {
  id: string; name: string; address: string; approval_status: string; availability_status: string; archived_at: string | null;
  published_revision_id: string | null; charger_approvals: string[];
  chargers: { id: string; availability_status: string; archived_at: string | null; connector_type: string;
    charger_type: string; power_kw: number; approval_status: string }[];
  evidence: { id: string; filename: string; document_type: string; created_at: string; target: "station" | "charger"; connector_type: string | null;
    outcome: string | null; confidence: number | null; findings: string[] | null; completed_at: string | null }[];
  gallery_history: { revision_id: string; approval_status: string; is_published: boolean; created_at: string; photos: Schema["GalleryPhoto"][] }[];
};

type AccountDetails = Schema["AccountDirectoryEntry"] & {
  role: "driver" | "operator";
  stations?: AdminStation[];
  vehicles?: {make:string;model:string;registration_number:string;connector_type:string;archived_at:string|null}[];
  payout_destination?: Schema["OperatorProfile"]["payout_destination"];
  profile_documents?: Schema["OperatorDocuments"];
};

export default async function AccountDetailsPage({ params, searchParams }: {
  params: Promise<{accountId:string}>; searchParams: Promise<HistorySearch>;
}) {
  const { account, token } = await requireWorkspace("admin");
  const { accountId } = await params;
  const search = await searchParams;
  const pages = { booking_cursor: searchValue(search.booking_cursor), payment_cursor: searchValue(search.payment_cursor),
    complaint_offset: searchValue(search.complaint_offset) };
  const path = `/admin/accounts/${accountId}`;
  const pageLink = (key: keyof typeof pages, value: string | undefined, anchor: string) =>
    path + query({ ...pages, [key]: value }) + anchor;
  let details: AccountDetails;
  try {
    details = await api(`/api/v1/admin/accounts/${encodeURIComponent(accountId)}?include_history=false`, {}, token);
  } catch (error) {
    if (error instanceof ApiError && (error.status === 404 || error.status === 422)) notFound();
    throw error;
  }
  let history: Schema["DriverAccountHistory"] | undefined;
  let historyError: string | undefined;
  if (details.role === "driver") {
    try {
      history = await api(`/api/v1/admin/accounts/${encodeURIComponent(accountId)}/history${query(pages)}`, {}, token);
    } catch (error) {
      if (!(error instanceof ApiError) || error.status !== 422) throw error;
      historyError = error.message;
    }
  }
  return <OperationsPage account={account} active={details.role === "operator" ? "/admin/accounts?role=operator" : "/admin/accounts"}
    title={details.company || details.display_name}>
    <Link className="breadcrumb" href={details.role === "operator" ? "/admin/accounts?role=operator" : "/admin/accounts"}>
      ← {details.role === "operator" ? "Operators" : "User directory"}
    </Link>
    <section className="surface roomy">
      <p>{details.display_name}</p>{details.email && <p>{details.email} <span className={`badge ${details.email_verified_at ? "green" : "subtle"}`}>
        {details.email_verified_at ? `Verified ${istDate(details.email_verified_at)}` : "Email unverified"}</span></p>}{details.phone && <p>{details.phone}</p>}
      <p>Joined {istDate(details.created_at)}</p>
      {details.role === "operator" && <dl className="booking-facts">
        <div><dt>Operator type</dt><dd>{details.operator_type ? operatorTypes[details.operator_type] : "—"}</dd></div>
        <div><dt>Account</dt><dd><Status status={details.account_status} /></dd></div>
        <div><dt>Listing verification</dt><dd>{details.verification_status ? listingStates[details.verification_status] : "—"}</dd></div>
        <div><dt>Stations</dt><dd>{details.station_count}</dd></div>
        <div><dt>Payout destination</dt><dd>{details.payout_destination ? titleCase(details.payout_destination) : "—"}</dd></div>
      </dl>}
    </section>
    {details.role === "driver" ? <><section className="surface roomy"><h2>Vehicles</h2>
      {!details.vehicles?.length && <Empty>No vehicles.</Empty>}
      <ul className="activity-list">{details.vehicles?.map((vehicle, index) => <li key={index}>
        {vehicle.make} {vehicle.model} · {vehicle.registration_number} · {vehicle.connector_type}
        {vehicle.archived_at && " · Archived"}</li>)}</ul>
    </section>{historyError && <section className="surface roomy stack-list">
      <p className="form-error" role="alert">{historyError}</p><Link href={path} className="outline-button">Reset history pages</Link>
    </section>}{history && <><section id="user-bookings" className="surface roomy stack-list"><h2>Booking history ({details.booking_count} total)</h2>
      {!history.bookings.bookings.length && <Empty>No bookings on this page.</Empty>}
      <ul className="activity-list">{history.bookings.bookings.map((booking) => <li key={booking.id}>
        <div className="card-heading"><strong>{booking.station_name}</strong><Status status={booking.status} /></div>
        <p>{istDate(booking.starts_at)} · {istRange(booking.starts_at, booking.ends_at)}</p>
        <p>{booking.vehicle} · {booking.vehicle_registration} · {booking.connector_type}</p>
        {booking.vehicle_battery_kwh != null && <p className="muted">Battery at booking · {booking.vehicle_battery_kwh} kWh</p>}
        <p>{rupees(booking.amount_paise)} · {titleCase(booking.payment_status)}
          {booking.complaint_status && ` · Complaint ${titleCase(booking.complaint_status)}`}</p>
        <p className="muted">Booking {booking.id}</p>
      </li>)}</ul>
      {(pages.booking_cursor || history.bookings.next_cursor) && <nav className="inline-form" aria-label="User booking history pages">
        {pages.booking_cursor && <Link className="outline-button" href={pageLink("booking_cursor", undefined, "#user-bookings")}>Newest bookings</Link>}
        {history.bookings.next_cursor && <Link className="outline-button" href={pageLink("booking_cursor", history.bookings.next_cursor, "#user-bookings")}>Older bookings</Link>}
      </nav>}
    </section><section id="user-payments" className="surface roomy stack-list"><h2>Payment history</h2>
      {!history.payments.entries.length && <Empty>No payment activity.</Empty>}
      <ul className="activity-list">{history.payments.entries.map((entry) => <li key={`${entry.kind}-${entry.id}`}>
        <div className="card-heading"><strong>{entry.station_name}</strong><Status status={entry.kind === "payment" ? "paid" : entry.kind === "refund" ? entry.refund_status === "pending" ? "refund_pending" : entry.refund_status === "failed" ? "refund_failed" : "refunded" : "declined"} /></div>
        <p>{rupees(entry.amount_paise)} · {istDate(entry.occurred_at)} · {istTime(entry.occurred_at)} IST</p>
        <p className="muted">Booking {entry.booking_id}</p>{(entry.gateway_reference || entry.payment_reference) && <p className="muted">Transaction reference {entry.gateway_reference || entry.payment_reference}</p>}
      </li>)}</ul>
      {(pages.payment_cursor || history.payments.older_cursor) && <nav className="inline-form" aria-label="User payment history pages">
        {pages.payment_cursor && <Link className="outline-button" href={pageLink("payment_cursor", undefined, "#user-payments")}>Newest entries</Link>}
        {history.payments.older_cursor && <Link className="outline-button" href={pageLink("payment_cursor", history.payments.older_cursor, "#user-payments")}>Older entries</Link>}
      </nav>}
    </section><section id="user-complaints" className="surface roomy stack-list"><h2>Complaints</h2>
      {!history.complaints.length && <Empty>No complaints on this page.</Empty>}
      <ul className="activity-list">{history.complaints.map((complaint) => <li key={complaint.id}>
        <div className="card-heading"><strong>{complaint.station_name} · {titleCase(complaint.category)}</strong><Status status={complaint.status} /></div>
        <p>{complaint.description}</p><p className="muted">Booking {complaint.booking_id} · {istDate(complaint.created_at)}</p>
        <ComplaintPhotos complaintId={complaint.id} photos={complaint.photos} />
        <ul className="activity-list">{complaint.events.map((event, index) => <li key={index}>
          {titleCase(event.action)} · {titleCase(event.role)} · {istDate(event.created_at)} · {istTime(event.created_at)} IST
          {event.remark && <p>{event.remark}</p>}
        </li>)}</ul>
      </li>)}</ul>
      {(Number(pages.complaint_offset ?? 0) > 0 || history.next_complaint_offset != null) && <nav className="inline-form" aria-label="User complaint history pages">
        {Number(pages.complaint_offset ?? 0) > 0 && <Link className="outline-button" href={pageLink("complaint_offset", String(Math.max(0, Number(pages.complaint_offset) - 25)), "#user-complaints")}>Previous page</Link>}
        {history.next_complaint_offset != null && <Link className="outline-button" href={pageLink("complaint_offset", String(history.next_complaint_offset), "#user-complaints")}>Next page</Link>}
      </nav>}
    </section></>}</> : <><section className="stack-list"><h2>Operator verification documents</h2>
      {details.profile_documents && <div className="surface roomy">
        <strong>Required for new submissions</strong>
        <p>{details.profile_documents.policy.required_documents.map(documentLabel).join(", ") || "No required profile documents"}</p>
        {!details.profile_documents.documents.length && <p className="muted">No operator documents uploaded.</p>}
        <ul className="stack-list">{details.profile_documents.documents.map((document) => <li className="tinted-panel" key={document.id}>
          <span className="small-label muted">{document.is_current ? "Current version" : "Previous version"}</span>
          <ProfileDocumentResult document={document} />
        </li>)}</ul>
      </div>}
    </section><section className="stack-list"><h2>Stations</h2>
      {!details.stations?.length && <Empty>This operator has no stations yet.</Empty>}
      <ul className="stack-list">{details.stations?.map((station) => <StationCard key={station.id} station={station} />)}</ul>
    </section></>}
  </OperationsPage>;
}

function StationCard({ station }: { station: AdminStation }) {
  const canGovern = !station.archived_at && station.availability_status !== "closed";
  const chargerCount = station.chargers.filter((charger) => !charger.archived_at).length;
  return <li className="surface roomy stack-list">
      <div>
        <div className="card-heading"><h3>{station.name}</h3>
          <Status status={station.archived_at ? "archived" : station.availability_status} /></div>
        <p className="muted">{station.address}</p>
        <p>Latest submission <Status status={station.approval_status} /></p>
      </div>
      <details className="edit-panel"><summary>Chargers ({chargerCount})</summary>
        {!station.chargers.length && <p className="muted">No chargers at this station.</p>}
        <ul className="activity-list">{station.chargers.map((charger) => <li key={charger.id}>
          <strong>{charger.connector_type} · {charger.charger_type} · {Number(charger.power_kw)} kW</strong>
          <dl className="booking-facts">
            <div><dt>Latest submission</dt><dd><Status status={charger.approval_status} /></dd></div>
            <div><dt>Availability</dt><dd><Status status={charger.archived_at ? "archived" : charger.availability_status} /></dd></div>
            {charger.archived_at && <div><dt>Retired</dt><dd>{istDate(charger.archived_at)} · {istTime(charger.archived_at)} IST</dd></div>}
          </dl>
          {charger.archived_at && <Link className="outline-button" href={`/admin/audit${query({ target_id: charger.id })}`}>Retirement audit trail</Link>}
        </li>)}</ul>
      </details>
      {station.gallery_history.some((gallery) => gallery.photos.length) && <details className="edit-panel">
        <summary>Station gallery history</summary>
        <ul className="stack-list">{station.gallery_history.map((gallery) => <li className="tinted-panel stack-list" key={gallery.revision_id}>
          <div className="card-heading"><strong>{istDate(gallery.created_at)} · {istTime(gallery.created_at)} IST</strong>
            <Status status={gallery.is_published ? "published" : gallery.approval_status} /></div>
          {gallery.photos.length ? <GalleryPreviews photos={gallery.photos} /> : <p className="muted">No gallery photos.</p>}
        </li>)}</ul>
      </details>}
      {station.evidence.length > 0 && <details className="edit-panel"><summary>Listing evidence ({station.evidence.length})</summary>
        <ul className="activity-list">{station.evidence.map((proof) => <li key={proof.id}>
          <div className="card-heading"><strong>{documentLabel(proof.document_type)} · {proof.filename}</strong>
            <Status status={proof.outcome ?? "No result recorded"} /></div>
          <p className="muted">{proof.connector_type ? `${proof.connector_type} charger` : titleCase(proof.target)} submission · {istDate(proof.created_at)}</p>
          {proof.completed_at && <p>Checked {istDate(proof.completed_at)}{proof.confidence != null && ` · ${proof.confidence}% confidence`}</p>}
          {Boolean(proof.findings?.length) && <ul className="activity-list">{proof.findings?.map((finding, index) => <li key={index}>{displayCopy(finding)}</li>)}</ul>}
          <a className="outline-button" href={`/api/proofs/${proof.id}`}>Download evidence</a>
        </li>)}</ul>
      </details>}
      {canGovern && <WorkflowForm action={adminTool}>
        <input type="hidden" name="action" value="govern" /><input type="hidden" name="id" value={station.id} />
        <label className="field-label">Reason<input className="field" name="reason" required maxLength={600} /></label>
        <div className="inline-form">
          {station.availability_status === "suspended" ? <button className="green-button" name="decision" value="reactivate">Reactivate</button>
            : <button className="outline-button" name="decision" value="suspend">Suspend station</button>}
          <button className="outline-button danger-button" name="decision" value="close">Close permanently</button>
        </div>
      </WorkflowForm>}
      {canGovern && (station.published_revision_id || station.charger_approvals.length > 0) &&
        <details className="edit-panel"><summary>Revoke an approval</summary>
          {station.published_revision_id && <WorkflowForm action={adminTool}>
            <input type="hidden" name="action" value="revoke" /><input type="hidden" name="target" value="station" />
            <input type="hidden" name="id" value={station.published_revision_id} />
            <label className="field-label">Station revocation reason<input className="field" name="reason" required maxLength={600} /></label>
            <button className="outline-button danger-button">Revoke station approval</button>
          </WorkflowForm>}
          {station.charger_approvals.length > 0 && <WorkflowForm action={adminTool}>
            <input type="hidden" name="action" value="revoke" /><input type="hidden" name="target" value="charger" />
            <label className="field-label">Charger approval<select name="id" className="field">{station.charger_approvals.map((id) =>
              <option value={id} key={id}>{id}</option>)}</select></label>
            <label className="field-label">Charger revocation reason<input className="field" name="reason" required maxLength={600} /></label>
            <button className="outline-button danger-button">Revoke charger approval</button>
          </WorkflowForm>}
        </details>}
    </li>;
}
