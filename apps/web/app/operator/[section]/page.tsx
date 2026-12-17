import { notFound } from "next/navigation";
import { api, requireWorkspace } from "@/lib/api";
import { istDate, rupees } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";
import { operatorTool } from "@/app/operations-actions";
import { AppealCards, ComplaintCards, Empty, OperationsPage, Status } from "@/app/operations-ui";
import type { Appeal, Complaint } from "@/app/operations-ui";
import { WorkflowForm } from "@/app/workflow-form";

type Wallet = {
  pending_paise: number; redeemable_paise: number; paid_paise: number; commission_paise: number;
  minimum_withdrawal_paise: number;
  withdrawals: { id: string; amount_paise: number; status: string; created_at: string; reason?: string }[];
};

export default async function OperatorPage({ params }: { params: Promise<{section:string}> }) {
  const { section } = await params;
  const { account, token } = await requireWorkspace("operator");
  if (section === "appeals") {
    const rows = await api<Appeal[]>("/api/v1/operator/appeals", {}, token);
    return <OperationsPage account={account} title="Listing appeals"><AppealCards rows={rows} /></OperationsPage>;
  }
  if (section === "complaints") {
    const complaints = await api<Complaint[]>("/api/v1/complaints", {}, token);
    return <OperationsPage account={account} title="Complaints & resolution"><ComplaintCards items={complaints} role="operator" /></OperationsPage>;
  }
  if (section === "reviews") {
    const reviews = await api<Schema["StationReview"][]>("/api/v1/operator/reviews", {}, token);
    const groups = new Map<string, typeof reviews>();
    for (const review of reviews) {
      const group = groups.get(review.station_id) ?? [];
      group.push(review);
      groups.set(review.station_id, group);
    }
    return <OperationsPage account={account} title="Station reviews">
      {!reviews.length && <Empty>Completed booking reviews will appear here.</Empty>}
      {[...groups.entries()].map(([station, group]) => <section className="surface roomy" key={station}>
        <h2>{group[0].station_name} · {(group.reduce((sum, review) => sum + review.rating, 0) / group.length).toFixed(1)} / 5</h2>
        <ul className="activity-list">{group.map((review) => <li key={review.booking_id}>
          <strong>{review.rating} / 5</strong> · {review.reviewer} · {istDate(review.created_at)}<p>{review.content}</p>
        </li>)}</ul>
      </section>)}
    </OperationsPage>;
  }
  if (section !== "wallet") notFound();
  const wallet = await api<Wallet>("/api/v1/operator/wallet", {}, token);
  return <OperationsPage account={account} title="Wallet & payouts">
    <dl className="metrics">{[["Pending in escrow",wallet.pending_paise],["Redeemable",wallet.redeemable_paise],
      ["Paid out",wallet.paid_paise],["Platform commission",wallet.commission_paise]].map(([name, amount]) =>
      <div className="surface roomy" key={name}><dt>{name}</dt><dd>{rupees(Number(amount))}</dd></div>)}</dl>
    <section className="surface roomy"><h2>Request withdrawal</h2>
      <p className="muted">Minimum {rupees(wallet.minimum_withdrawal_paise)}. Withdrawals use the demo payout account.</p>
      <WorkflowForm action={operatorTool}><input type="hidden" name="action" value="withdraw" />
        <label className="field-label">Amount in rupees<input className="field" type="number" name="amount"
          min={wallet.minimum_withdrawal_paise / 100} step=".01" required /></label>
        <button className="green-button" disabled={wallet.redeemable_paise < wallet.minimum_withdrawal_paise}>Request withdrawal</button>
      </WorkflowForm>
    </section>
    {!wallet.withdrawals.length && <Empty>No withdrawal requests yet.</Empty>}
    <ul className="stack-list">{wallet.withdrawals.map((row) => <li className="surface row-card" key={row.id}>
      <div><strong>{rupees(row.amount_paise)}</strong><p>{istDate(row.created_at)}</p><p>{row.reason}</p></div><Status status={row.status} />
    </li>)}</ul>
  </OperationsPage>;
}
