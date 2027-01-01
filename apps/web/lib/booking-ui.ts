export const demoStationRevisionId = "f9063ac9-ef28-5256-9091-f3da98b09cc6";

const money = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 });
const day = new Intl.DateTimeFormat("en-IN", { weekday: "short", day: "numeric", month: "short", timeZone: "Asia/Kolkata" });
const time = new Intl.DateTimeFormat("en-IN", { hour: "numeric", minute: "2-digit", timeZone: "Asia/Kolkata" });
const calendar = new Intl.DateTimeFormat("en-CA", { year: "numeric", month: "2-digit", day: "2-digit", timeZone: "Asia/Kolkata" });

export const connectors = ["CCS2", "Type 2", "CHAdeMO", "GB/T", "NACS"] as const;
export const amenities = ["Washroom", "Café", "Parking", "Waiting area", "Wi-Fi", "24/7 security"] as const;
export const maxSubmissionChargers = 10;

export function rupees(paise: number) {
  return money.format(paise / 100);
}

export function istDay(date = new Date()) {
  return calendar.format(date);
}

export function istDate(date: string) {
  return day.format(new Date(date));
}

export function istTime(date: string) {
  return time.format(new Date(date));
}

export function istRange(start: string, end: string) {
  return `${istTime(start)}–${istTime(end)} IST`;
}

export function titleCase(status: string) {
  const labels: Record<string, string> = {
    test_paid: "Paid", test_payment: "Payment", demo_wallet: "Wallet", demo_bank: "Bank transfer",
    local_test: "ChargeLink", razorpay_test: "Razorpay", razorpayx_test: "Bank transfer",
    nvidia_document_review_requested: "Document verification requested", nvidia_document_review_finished: "Document verification completed",
    operator_document_ai_review_finished: "Operator document verification completed",
    reconcile_payment: "Payment status checked", reconcile_refund: "Refund status checked", reconcile_payout: "Payout status checked",
    admin_account_provisioned: "Administrator account created", gateway_payment_captured: "Payment received",
    gateway_extra_capture: "Additional payment received", verification_sample_reviewed: "Approval audit completed",
    consent_required: "Document confirmation required", awaiting_station: "Awaiting station address",
  };
  if (labels[status]) return labels[status];
  return status.replaceAll("_", " ").replace(/^./, (letter) => letter.toUpperCase());
}

export function query(values: Record<string, string | undefined>): "" | `?${string}` {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) if (value) params.set(key, value);
  const search = params.toString();
  return search ? `?${search}` : "";
}
