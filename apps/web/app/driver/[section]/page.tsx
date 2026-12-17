import Link from "next/link";
import { notFound } from "next/navigation";
import { api, ApiError, requireWorkspace } from "@/lib/api";
import { istDate, rupees, titleCase } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";
import { driverTool } from "@/app/operations-actions";
import { ComplaintCards, Empty, OperationsPage, Status } from "@/app/operations-ui";
import type { Complaint } from "@/app/operations-ui";
import { WorkflowForm } from "@/app/workflow-form";

type Favorite = { id: string; name: string; location: string; availability_status: string; bookable: boolean };
type Payment = {
  booking_id: string; reference: string; station_name: string; amount_paise: number;
  status: string; created_at: string; refund_paise: number | null; refunded_at: string | null;
};

export default async function DriverPage({ params, searchParams }: {
  params: Promise<{ section: string }>;
  searchParams: Promise<{ booking?: string }>;
}) {
  const { section } = await params;
  const { account, token } = await requireWorkspace("driver");
  if (section === "favorites") {
    const rows = await api<Favorite[]>("/api/v1/driver/favorites", {}, token);
    return <OperationsPage account={account} title="Favorite stations">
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
  if (section === "payments") {
    const rows = await api<Payment[]>("/api/v1/driver/payments", {}, token);
    return <OperationsPage account={account} title="Payment history">
      {!rows.length && <Empty>Your payment attempts and refunds will appear here.</Empty>}
      <ul className="stack-list">{rows.map((row) => <li className="surface row-card" key={row.reference}>
        <div><h2>{row.station_name}</h2><p>{rupees(row.amount_paise)} · {istDate(row.created_at)}</p>
          <p className="muted">Test reference {row.reference}</p>
          {row.refund_paise && row.refunded_at && <p>{rupees(row.refund_paise)} refunded · {istDate(row.refunded_at)}</p>}
          <Link href={`/driver/bookings/${row.booking_id}`}>View booking</Link></div><Status status={row.status} />
      </li>)}</ul>
    </OperationsPage>;
  }
  if (section === "complaints") {
    const rows = await api<Complaint[]>("/api/v1/complaints", {}, token);
    const { booking } = await searchParams;
    let selected: Schema["BookingView"] | null = null;
    if (booking && !rows.some((row) => row.booking_id === booking)) {
      try {
        selected = await api<Schema["BookingView"]>(`/api/v1/driver/bookings/${booking}`, {}, token);
      } catch (error) {
        if (!(error instanceof ApiError) || (error.status !== 404 && error.status !== 422)) throw error;
      }
    }
    return <OperationsPage account={account} title="Charging complaints">
      {selected?.can_report_issue && <section className="surface roomy"><h2>Report an issue at {selected.station_name}</h2>
        <WorkflowForm action={driverTool}>
          <input type="hidden" name="id" value={selected.id} /><input type="hidden" name="action" value="report" />
          <label className="field-label">Category<select className="field" name="category">
            {["charger_fault", "operator_unavailable", "other"].map((value) => <option key={value} value={value}>{titleCase(value)}</option>)}</select></label>
          <label className="field-label">Describe the issue<textarea className="field" name="description" maxLength={600} required /></label>
          <label className="field-label">Photo (optional)<input className="field" name="photo" type="file" accept="image/*" /></label>
          <button className="green-button">Submit complaint</button>
        </WorkflowForm>
      </section>}
      <ComplaintCards items={rows} role="driver" />
    </OperationsPage>;
  }
  notFound();
}
