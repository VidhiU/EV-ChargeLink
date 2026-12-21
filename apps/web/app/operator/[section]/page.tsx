import Link from "next/link";
import { notFound } from "next/navigation";
import { api, requireWorkspace } from "@/lib/api";
import { istDate, istTime, rupees, titleCase } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";
import { operatorTool } from "@/app/operations-actions";
import { AppealCards, Empty, OperationsPage, Status } from "@/app/operations-ui";
import type { Appeal } from "@/app/operations-ui";
import { ComplaintHistory } from "@/app/complaint-history";
import { WorkflowForm } from "@/app/workflow-form";
import { ReviewList } from "../review-list";
import { ledgerFilters, PaymentLedger } from "@/app/payment-ledger";
import type { HistorySearch } from "@/app/booking-history-filters";

export default async function OperatorPage({ params, searchParams }: { params: Promise<{section:string}>; searchParams: Promise<HistorySearch> }) {
  const { section } = await params;
  const { account, token } = await requireWorkspace("operator");
  if (section === "appeals") {
    const rows = await api<Appeal[]>("/api/v1/operator/appeals", {}, token);
    return <OperationsPage account={account} title="Listing appeals"><AppealCards rows={rows} /></OperationsPage>;
  }
  if (section === "complaints") {
    return <OperationsPage account={account} title="Complaints & resolution">
      <ComplaintHistory role="operator" token={token} search={await searchParams} path="/operator/complaints" />
    </OperationsPage>;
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
        <ReviewList reviews={group} />
      </section>)}
    </OperationsPage>;
  }
  if (section !== "wallet") notFound();
  const filters = ledgerFilters(await searchParams);
  const [wallet, records] = await Promise.all([
    api<Schema["WalletSummary"]>("/api/v1/operator/wallet", {}, token),
    api<Schema["PaymentRecord"][]>(`/api/v1/operator/wallet/entries${filters.request}`, {}, token),
  ]);
  return <OperationsPage account={account} title="Wallet & payouts">
    <dl className="metrics">{[["Pending in escrow",wallet.pending_paise],["Redeemable",wallet.redeemable_paise],
      ["Awaiting payout",wallet.reserved_paise - wallet.paid_paise],["Paid out",wallet.paid_paise],["Platform commission",wallet.commission_paise]].map(([name, amount]) =>
      <div className="surface roomy" key={name}><dt>{name}</dt><dd>{rupees(Number(amount))}</dd></div>)}</dl>
    <section className="surface roomy"><h2>Request withdrawal</h2>
      <p className="muted">Minimum {rupees(wallet.minimum_withdrawal_paise)}. Destination: {titleCase(wallet.payout_destination)}.</p>
      <Link className="breadcrumb" href="/operator/profile">Manage payout destination</Link>
      <WorkflowForm action={operatorTool}><input type="hidden" name="action" value="withdraw" />
        <label className="field-label">Amount in rupees<input className="field" type="number" name="amount"
          min={wallet.minimum_withdrawal_paise / 100} step=".01" required /></label>
        <button className="green-button" disabled={wallet.redeemable_paise < wallet.minimum_withdrawal_paise}>Request withdrawal</button>
      </WorkflowForm>
    </section>
    <PaymentLedger records={records} filters={filters} />
    <h2>Withdrawal history</h2>{!wallet.withdrawals.length && <Empty>No withdrawal requests yet.</Empty>}
    <ul className="stack-list">{wallet.withdrawals.map((row) => <li className="surface row-card" key={row.id}>
      <div><strong>{rupees(row.amount_paise)}</strong><p>{istDate(row.created_at)} · {istTime(row.created_at)} IST</p>
        <p>{titleCase(row.payout_destination)}</p>{row.payout_reference && <p className="booking-code">{row.payout_reference}</p>}
        {row.decided_at && <p>Processed {istDate(row.decided_at)} · {istTime(row.decided_at)} IST</p>}{row.reason && <p>{row.reason}</p>}
      </div><Status status={row.status} />
    </li>)}</ul>
  </OperationsPage>;
}
