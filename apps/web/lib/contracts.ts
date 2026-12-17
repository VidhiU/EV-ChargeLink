import type { components } from "./api.generated";

export type Schema = components["schemas"];
export type Role = Schema["Identity"]["role"];

export const roles = {
  driver: { label: "Driver", title: "Driver workspace" },
  operator: { label: "Operator", title: "Operator workspace" },
  admin: { label: "Admin", title: "Admin workspace" },
} satisfies Record<Role, { label: string; title: string }>;

export function isRole(value: unknown): value is Role {
  return value === "driver" || value === "operator" || value === "admin";
}

export type Identity = Schema["Identity"];
export type SessionStarted = Schema["SessionStarted"];
export type OtpStarted = Schema["OtpStarted"];
export type Vehicle = Schema["VehicleSummary"];
export type Station = Schema["StationSummary"];
export type AdminOverview = Schema["AdminOverview"];
export type SignInState = { error?: string; challengeId?: string };
