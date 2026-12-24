import Link from "next/link";
import { notFound } from "next/navigation";
import { api, ApiError, requireWorkspace } from "@/lib/api";
import type { Schema } from "@/lib/contracts";
import { driverTool } from "@/app/operations-actions";
import { Empty, OperationsPage } from "@/app/operations-ui";
import { ComplaintHistory } from "@/app/complaint-history";
import { searchValue, type HistorySearch } from "@/app/booking-history-filters";
import { WorkflowForm } from "@/app/workflow-form";
import { ReportIssueForm } from "../report-issue-form";

type Favorite = { id: string; name: string; location: string; availability_status: string; bookable: boolean };

export default async function DriverPage({ params, searchParams }: {
  params: Promise<{ section: string }>;
  searchParams: Promise<HistorySearch>;
}) {
  const { section } = await params;
  const { account, token } = await requireWorkspace("driver");
  if (section === "favorites") {
    const rows = await api<Favorite[]>("/api/v1/driver/favorites", {}, token);
    return <OperationsPage account={account} active="/driver/favorites" title="Favorite stations">
      {!rows.length && <Empty>Save a station from its details page to find it here.</Empty>}
      <ul className="stack-list">{rows.map((row) => <li className="surface row-card" key={row.id}>
        <div><h2>{row.name}</h2><p className="muted">{row.location}</p>
          <p>{row.bookable ? <Link href={`/driver/stations/${row.id}`}>View station</Link>
            : row.availability_status === "closed" ? "This charging station has permanently closed." : "This charging station is temporarily unavailable."}</p></div>
        <WorkflowForm action={driverTool}><input type="hidden" name="id" value={row.id} />
          <input type="hidden" name="action" value="unfavorite" /><button className="outline-button">Remove favorite</button>
        </WorkflowForm>
      </li>)}</ul>
    </OperationsPage>;
  }
  if (section === "complaints") {
    const search = await searchParams;
    const booking = searchValue(search.booking);
    let selected: Schema["BookingView"] | null = null;
    if (booking) {
      try {
        selected = await api<Schema["BookingView"]>(`/api/v1/driver/bookings/${booking}`, {}, token);
      } catch (error) {
        if (!(error instanceof ApiError) || (error.status !== 404 && error.status !== 422)) throw error;
      }
    }
    return <OperationsPage account={account} active="/driver/complaints" title="Charging complaints">
      {selected?.can_report_issue && <section className="surface roomy"><h2>Report an issue at {selected.station_name}</h2>
        <ReportIssueForm bookingId={selected.id} />
      </section>}
      <ComplaintHistory role="driver" token={token} search={search} path="/driver/complaints" />
    </OperationsPage>;
  }
  notFound();
}
