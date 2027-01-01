"use server";

import { revalidatePath } from "next/cache";
import { api, ApiError, getSession, requireWorkspace } from "@/lib/api";
import { isRole } from "@/lib/contracts";
import { sampleFileLimit } from "@/lib/uploads";
import { titleCase } from "@/lib/booking-ui";
import type { FormState } from "./workflow-form";

const field = (form: FormData, key: string) => String(form.get(key) ?? "").trim();
const json = (body: unknown, method = "POST") => ({ method, body: JSON.stringify(body) });
const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

function id(form: FormData) {
  const value = field(form, "id");
  if (!uuid.test(value)) throw new ApiError(422, "Choose a valid record.");
  return value;
}

function paise(value: string) {
  if (!/^\d{1,9}(?:\.\d{1,2})?$/.test(value)) throw new ApiError(422, "Enter an amount in rupees.");
  const [whole, fraction = ""] = value.split(".");
  return Number(whole) * 100 + Number(fraction.padEnd(2, "0"));
}

function handle(error: unknown): FormState {
  return { error: error instanceof ApiError && error.status < 500 ? error.message : "ChargeLink could not save the change." };
}

export async function driverTool(_: FormState, form: FormData): Promise<FormState> {
  const { token } = await requireWorkspace("driver");
  try {
    const target = id(form);
    const action = field(form, "action");
    switch (action) {
      case "favorite":
      case "unfavorite":
        await api(`/api/v1/driver/favorites/${target}`, { method: action === "favorite" ? "PUT" : "DELETE" }, token);
        revalidatePath("/driver");
        revalidatePath("/driver/favorites");
        revalidatePath(`/driver/stations/${target}`);
        break;
      case "report": {
        const uploads = form.getAll("photos").filter((item): item is File => item instanceof File && item.size > 0);
        if (uploads.length > 4) throw new ApiError(422, "Choose up to four photos.");
        if (uploads.some((upload) => upload.size > sampleFileLimit)) throw new ApiError(422, "Each photo must be no larger than 2 MB.");
        const photos = await Promise.all(uploads.map(async (upload) => ({
          filename: upload.name, base64: Buffer.from(await upload.arrayBuffer()).toString("base64"),
        })));
        await api(`/api/v1/driver/bookings/${target}/complaint`, json({
          category: field(form, "category"), description: field(form, "description"), photos,
        }), token);
        revalidatePath("/driver/complaints");
        revalidatePath(`/driver/bookings/${target}`);
        break;
      }
      case "review":
        await api(`/api/v1/driver/bookings/${target}/review`, json({
          rating: Number(field(form, "rating")), content: field(form, "content"),
        }), token);
        revalidatePath(`/driver/bookings/${target}`);
        break;
      case "remove-review":
        await api(`/api/v1/driver/bookings/${target}/review`, { method: "DELETE" }, token);
        revalidatePath(`/driver/bookings/${target}`);
        break;
      case "archive-vehicle":
        await api(`/api/v1/driver/vehicles/${target}`, { method: "DELETE" }, token);
        revalidatePath("/driver/vehicles");
        break;
      case "edit-vehicle":
        await api(`/api/v1/driver/vehicles/${target}`, json({
          make: field(form, "make"), model: field(form, "model"), registration_number: field(form, "registration"),
          connector_type: field(form, "connector"), battery_kwh: field(form, "battery"),
          max_ac_kw: field(form, "max_ac") || null, max_dc_kw: field(form, "max_dc") || null,
          is_default: form.has("is_default"),
        }, "PATCH"), token);
        revalidatePath("/driver/vehicles");
        break;
      default:
        throw new ApiError(422, "Choose an action.");
    }
    return { notice: "Saved." };
  } catch (error) {
    return handle(error);
  }
}

export async function operatorTool(_: FormState, form: FormData): Promise<FormState> {
  const { token } = await requireWorkspace("operator");
  try {
    const action = field(form, "action");
    if (action === "withdraw") {
      await api("/api/v1/operator/withdrawals", json({ amount_paise: paise(field(form, "amount")) }), token);
      revalidatePath("/operator/wallet");
      revalidatePath("/operator/withdrawals");
      return { notice: "Withdrawal requested." };
    }
    const target = id(form);
    if (action === "appeal") {
      await api(`/api/v1/operator/appeals/${target}`, json({ reason: field(form, "reason") }), token);
      revalidatePath("/operator/appeals");
    } else if (action === "cancel-booking") {
      await api(`/api/v1/operator/bookings/${target}/cancel`, json({
        category: field(form, "category"), reason: field(form, "reason"),
      }), token);
      revalidatePath("/operator/bookings");
      revalidatePath(`/operator/bookings/${target}`);
    } else if (action === "retire-charger") {
      await api(`/api/v1/operator/chargers/${target}/retire`, json({ reason: field(form, "reason") }), token);
      revalidatePath("/operator");
      revalidatePath("/operator/stations/[stationId]", "page");
      revalidatePath("/operator/bookings");
      return { notice: "Charger retired." };
    } else if (action === "station-state" || action === "charger-state") {
      const status = field(form, "status");
      if (status !== "active" && status !== "paused") throw new ApiError(422, "Choose an availability state.");
      const collection = action === "station-state" ? "stations" : "chargers";
      await api(`/api/v1/operator/${collection}/${target}/availability/${status}`, { method: "POST" }, token);
      revalidatePath("/operator", "page");
      revalidatePath("/operator/stations/[stationId]", "page");
    } else throw new ApiError(422, "Choose an action.");
    return { notice: "Saved." };
  } catch (error) {
    return handle(error);
  }
}

export async function saveOperatorProfile(_: FormState, form: FormData): Promise<FormState> {
  const { token } = await requireWorkspace("operator");
  try {
    await api("/api/v1/operator/profile", json({
      display_name: field(form, "display_name"), company: field(form, "company"),
      phone: field(form, "phone") || null, payout_destination: field(form, "payout_destination"),
    }, "PATCH"), token);
    revalidatePath("/operator/profile");
    revalidatePath("/operator/wallet");
    return { notice: "Profile saved." };
  } catch (error) {
    return handle(error);
  }
}

export async function adminTool(_: FormState, form: FormData): Promise<FormState> {
  const { token } = await requireWorkspace("admin");
  try {
    const action = field(form, "action");
    if (action === "settings") {
      await api("/api/v1/admin/settings", json({
        commission_bps: Math.round(Number(field(form, "commission_percent")) * 100), hold_minutes: Number(field(form, "hold_minutes")),
        escrow_hours: Number(field(form, "escrow_hours")), advance_days: Number(field(form, "advance_days")),
        escalation_hours: Number(field(form, "escalation_hours")), minimum_withdrawal_paise: paise(field(form, "minimum")),
      }, "PUT"), token);
      revalidatePath("/admin/settings");
    } else if (action === "verification-settings") {
      await api("/api/v1/admin/verification/settings", json({
        auto_decisions: form.has("auto_decisions"), approve_threshold: Number(field(form, "approve_threshold")),
        reject_threshold: Number(field(form, "reject_threshold")), audit_percent: Number(field(form, "audit_percent")),
        prior_approvals: Number(field(form, "prior_approvals")),
        max_auto_chargers: Number(field(form, "max_auto_chargers")),
        operator_explanation_detail: field(form, "operator_explanation_detail"),
        required_authorized_documents: form.getAll("required_authorized_documents").map(String),
        required_private_documents: form.getAll("required_private_documents").map(String),
      }, "PUT"), token);
      revalidatePath("/admin/verification");
    } else if (action === "appeal") {
      const appealId = id(form);
      await api(`/api/v1/admin/appeals/${appealId}`, json({
        decision: field(form, "decision"), reason: field(form, "reason"),
      }), token);
      revalidatePath("/admin/appeals");
      revalidatePath("/admin/reviews");
      revalidatePath(`/admin/reviews/appeals/${appealId}`);
      revalidatePath("/admin/audit");
    } else if (action === "review-verification-sample") {
      const sample = id(form);
      const decision = field(form, "decision");
      await api(`/api/v1/admin/verification/samples/${sample}/review`, json({
        action: decision, reason: field(form, "reason"),
      }), token);
      revalidatePath("/admin/verification/samples");
      revalidatePath(`/admin/verification/samples/${sample}`);
      revalidatePath("/admin/audit");
      if (decision === "revoked") {
        revalidatePath("/admin/accounts/[accountId]", "page");
        revalidatePath("/admin/accounts");
      }
      return { notice: "Audit review saved." };
    } else if (action === "revoke") {
      const target = field(form, "target");
      if (target !== "station" && target !== "charger") throw new ApiError(422, "Choose an approval.");
      await api(`/api/v1/admin/approvals/${target}/${id(form)}/revoke`, json({ reason: field(form, "reason") }), token);
      revalidatePath("/admin/accounts/[accountId]", "page");
      revalidatePath("/admin/accounts");
    } else if (action === "govern") {
      await api(`/api/v1/admin/stations/${id(form)}/governance`, json({
        action: field(form, "decision"), reason: field(form, "reason"),
      }), token);
      revalidatePath("/admin/accounts/[accountId]", "page");
    } else if (action === "recheck-payment-exception") {
      const exception = id(form);
      const kind = field(form, "kind");
      if (kind !== "refund" && kind !== "payout") throw new ApiError(422, "Choose a payment case.");
      const path = `/admin/payments/exceptions/${kind}/${exception}` as const;
      try {
        const result = await api<{ provider_status: string }>(`/api/v1${path}/recheck`, { method: "POST" }, token);
        revalidatePath("/admin/payments");
        revalidatePath("/admin/payments/exceptions");
        revalidatePath("/admin/withdrawals");
        revalidatePath("/admin/audit");
        return { notice: `Payment status: ${titleCase(result.provider_status)}.` };
      } catch (error) {
        if (error instanceof ApiError && error.status === 503) return { error: error.message };
        throw error;
      } finally {
        revalidatePath(path);
      }
    } else if (action === "withdrawal") {
      const withdrawal = id(form);
      await api(`/api/v1/admin/withdrawals/${withdrawal}`, json({
        action: field(form, "decision"), reason: field(form, "reason"),
      }), token);
      revalidatePath("/admin/withdrawals");
      revalidatePath(`/admin/withdrawals/${withdrawal}`);
    } else throw new ApiError(422, "Choose an action.");
    return { notice: "Saved." };
  } catch (error) {
    return handle(error);
  }
}

export async function complaintTool(_: FormState, form: FormData): Promise<FormState> {
  const role = field(form, "role");
  if (!isRole(role)) return { error: "Choose a workspace." };
  const { token } = await requireWorkspace(role);
  try {
    await api(`/api/v1/complaints/${id(form)}/decision`, json({
      action: field(form, "decision"), remark: field(form, "remark"),
    }), token);
    revalidatePath(`/${role}/complaints`);
    const booking = field(form, "booking_id");
    const station = field(form, "station_id");
    if (uuid.test(booking)) revalidatePath(`/driver/bookings/${booking}`);
    if (uuid.test(station)) revalidatePath(`/operator/stations/${station}`);
    return { notice: "Complaint updated." };
  } catch (error) {
    return handle(error);
  }
}

export async function readInbox(_: FormState): Promise<FormState> {
  const session = await getSession();
  if (!session) return { error: "Sign in first." };
  try {
    await api("/api/v1/notifications/read", { method: "POST" }, session.token);
    revalidatePath("/account/notifications");
    return { notice: "Notifications marked as read." };
  } catch (error) {
    return handle(error);
  }
}
