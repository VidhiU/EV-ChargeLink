import type { Schema } from "@/lib/contracts";

export function PayoutDestinationField({ value = "demo_wallet" }: { value?: Schema["OperatorProfile"]["payout_destination"] }) {
  return <label className="field-label">Payout destination
    <select className="field" name="payout_destination" defaultValue={value}>
      <option value="demo_wallet">Wallet</option>
      <option value="demo_bank">Bank transfer</option>
    </select>
  </label>;
}
