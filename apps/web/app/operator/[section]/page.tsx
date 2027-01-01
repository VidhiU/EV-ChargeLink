import Link from "next/link";
import { notFound } from "next/navigation";
import { api, requireWorkspace } from "@/lib/api";
import { rupees, titleCase } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";
import { operatorTool } from "@/app/operations-actions";
import { AppealCards, Empty, OperationsPage } from "@/app/operations-ui";
import type { Appeal } from "@/app/operations-ui";
import { ComplaintHistory } from "@/app/complaint-history";
import { WorkflowForm } from "@/app/workflow-form";
import { ReviewList } from "../review-list";
import { ledgerFilters, loadPaymentLedger, PaymentLedger } from "@/app/payment-ledger";
import type { HistorySearch } from "@/app/booking-history-filters";
import { WithdrawalHistory, WithdrawalList } from "@/app/withdrawal-history";

export default async function OperatorPage({ params, searchParams }: { params: Promise<{section:string}>; searchParams: Promise<HistorySearch> }) {
  const { section } = await params;
  const { account, token } = await requireWorkspace("operator");
  if (section === "appeals") {
    const rows = await api<Appeal[]>("/api/v1/operator/appeals", {}, token);
    return <OperationsPage account={account} active="/operator/appeals" title="Listing appeals"><AppealCards rows={rows} /></OperationsPage>;
  }
  if (section === "complaints") {
    return <OperationsPage account={account} active="/operator/complaints" title="Complaints & resolution">
      <ComplaintHistory role="operator" token={token} search={await searchParams} path="/operator/complaints" />
    </OperationsPage>;
  }
  if (section === "withdrawals") {
    return <OperationsPage account={account} active="/operator/withdrawals" title="Withdrawal history">
      <Link className="breadcrumb" href="/operator/wallet">← Wallet &amp; payouts</Link>
      <WithdrawalHistory role="operator" search={await searchParams} token={token} />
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
    return <OperationsPage account={account} active="/operator/reviews" title="Station reviews">
      {!reviews.length && <Empty>Completed booking reviews will appear here.</Empty>}
      {[...groups.entries()].map(([station, group]) => <section className="surface roomy" key={station}>
        <h2>{group[0].station_name} · {(group.reduce((sum, review) => sum + review.rating, 0) / group.length).toFixed(1)} / 5</h2>
        <ReviewList reviews={group} />
      </section>)}
    </OperationsPage>;
  }
  if (section !== "wallet") notFound();
  const filters = ledgerFilters(await searchParams);
  const [wallet, ledger] = await Promise.all([
    api<Schema["WalletSummary"]>("/api/v1/operator/wallet?withdrawal_limit=5", {}, token),
    loadPaymentLedger("operator", filters, token),
  ]);
  return <OperationsPage account={account} active="/operator/wallet" title="Wallet & payouts">
    <dl className="metrics">{[["Pending in escrow",wallet.pending_paise],["Redeemable",wallet.redeemable_paise],
      ["Awaiting payout",wallet.reserved_paise - wallet.paid_paise],["Paid out",wallet.paid_paise],["Platform commission",wallet.commission_paise]].map(([name, amount]) =>
      <div className="surface roomy" key={name}><dt>{name}</dt><dd>{rupees(Number(amount))}</dd></div>)}</dl>
    <section className="surface roomy"><h2>Request withdrawal</h2>
      <p className="muted">Minimum {rupees(wallet.minimum_withdrawal_paise)}. Destination: {titleCase(wallet.payout_destination)}.</p>
      <Link className="breadcrumb" href="/operator/profile">Manage payout destination</Link>
      <WorkflowForm action={operatorTool}><input type="hidden" name="action" value="withdraw" />
        <label className="field-label">Amount in rupees<input className="field" type="number" name="amount"
          min={wallet.minimum_withdrawal_paise / 100} max={Math.min(wallet.redeemable_paise / 100, 1000000000)}
          step=".01" required /></label>
        <button className="green-button" disabled={wallet.redeemable_paise < wallet.minimum_withdrawal_paise}>Request withdrawal</button>
      </WorkflowForm>
    </section>
    <PaymentLedger {...ledger} filters={filters} />
    <section className="stack-list">
      <div className="card-heading"><h2>Recent withdrawals</h2>
        <Link className="outline-button" href="/operator/withdrawals">View withdrawal history</Link>
      </div>
      {wallet.withdrawals.length ? <WithdrawalList rows={wallet.withdrawals} /> : <Empty>No withdrawal requests yet.</Empty>}
    </section>
  </OperationsPage>;
}
