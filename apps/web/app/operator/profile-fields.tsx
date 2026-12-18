import type { Schema } from "@/lib/contracts";

export function PayoutDestinationField({ value = "demo_wallet" }: { value?: Schema["OperatorProfile"]["payout_destination"] }) {
  return <label className="field-label">Demo payout destination
    <select className="field" name="payout_destination" defaultValue={value}>
      <option value="demo_wallet">Demo wallet</option>
      <option value="demo_bank">Demo bank transfer</option>
    </select>
    <span className="muted">Use a simulated destination. No bank details are collected.</span>
  </label>;
}
