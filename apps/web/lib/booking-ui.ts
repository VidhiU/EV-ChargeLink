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
  return status.replaceAll("_", " ").replace(/^./, (letter) => letter.toUpperCase());
}

export function query(values: Record<string, string | undefined>): "" | `?${string}` {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) if (value) params.set(key, value);
  const search = params.toString();
  return search ? `?${search}` : "";
}
