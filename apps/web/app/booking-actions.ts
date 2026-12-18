"use server";

import { randomUUID } from "node:crypto";
import { redirect } from "next/navigation";
import { revalidatePath } from "next/cache";
import { api, ApiError, requireWorkspace } from "@/lib/api";
import type { Schema } from "@/lib/contracts";
import type { FormState } from "./workflow-form";
import { sampleFileLimit, sampleFileLimitLabel } from "@/lib/uploads";

function value(form: FormData, key: string) {
  return String(form.get(key) ?? "").trim();
}

function errorState(error: unknown) {
  return { error: error instanceof ApiError && error.status < 500
    ? error.message : "ChargeLink could not save that change. Try again." };
}

const json = (payload: unknown) => ({ method: "POST", body: JSON.stringify(payload) });

function pricePaise(price: string) {
  if (!/^\d+(?:\.\d{1,2})?$/.test(price)) throw new ApiError(422, "Enter a price with up to two decimal places.");
  const [rupees, fraction = ""] = price.split(".");
  return Number(rupees) * 100 + Number(fraction.padEnd(2, "0"));
}

async function sampleProof(form: FormData, field: string) {
  const file = form.get(field);
  if (!(file instanceof File) || !file.size) return undefined;
  if (file.size > sampleFileLimit) throw new ApiError(422, `Use sample files no larger than ${sampleFileLimitLabel} each.`);
  return { filename: file.name, base64: Buffer.from(await file.arrayBuffer()).toString("base64") };
}

async function categorizedDocuments(form: FormData, types: readonly string[]) {
  const documents = await Promise.all(types.map(async (document_type) => {
    const proof = await sampleProof(form, document_type);
    return proof ? { ...proof, document_type } : undefined;
  }));
  return documents.filter((document) => document !== undefined);
}

async function stationData(form: FormData) {
  return {
    name: value(form, "station_name"),
    station_type: value(form, "station_type"),
    address: value(form, "address"),
    public_area: value(form, "public_area"),
    latitude: value(form, "latitude"),
    longitude: value(form, "longitude"),
    facilities: form.getAll("facilities").map(String),
    proof: await sampleProof(form, "station_proof"),
    documents: await categorizedDocuments(form, ["setup_photo", "installation_photo"]),
  };
}

async function chargerData(form: FormData) {
  const intervals = form.getAll("period_id").map((id) => ({
    weekday: Number(value(form, `weekday_${id}`)),
    opens_at: value(form, `opens_${id}`),
    closes_at: value(form, `closes_${id}`) || null,
  }));
  return {
    charger_type: value(form, "charger_type"),
    connector_type: value(form, "connector_type"),
    power_kw: value(form, "power_kw"),
    price_per_hour_paise: pricePaise(value(form, "price")),
    schedule: intervals,
    proof: await sampleProof(form, "charger_proof"),
    documents: await categorizedDocuments(form, ["charger_datasheet", "charger_photo"]),
  };
}

export async function submitStation(_: FormState, form: FormData): Promise<FormState> {
  const { token } = await requireWorkspace("operator");
  try {
    await api<Schema["SubmissionResult"]>("/api/v1/operator/stations", json({
      station: await stationData(form),
      charger: await chargerData(form),
    }), token);
  } catch (error) {
    return errorState(error);
  }
  revalidatePath("/operator");
  redirect("/operator");
}

export async function submitListingChange(_: FormState, form: FormData): Promise<FormState> {
  const { token } = await requireWorkspace("operator");
  const station = value(form, "station_id");
  const charger = value(form, "charger_id");
  const kind = value(form, "kind");
  try {
    if (kind === "station") {
      await api(`/api/v1/operator/stations/${station}/revisions`, json(await stationData(form)), token);
    } else if (charger) {
      await api(`/api/v1/operator/stations/${station}/chargers/${charger}/revisions`, json(await chargerData(form)), token);
    } else {
      await api(`/api/v1/operator/stations/${station}/chargers`, json(await chargerData(form)), token);
    }
  } catch (error) {
    return errorState(error);
  }
  revalidatePath("/operator");
  revalidatePath(`/operator/stations/${station}`);
  redirect(`/operator/stations/${station}`);
}

export async function uploadOperatorDocument(_: FormState, form: FormData): Promise<FormState> {
  const { token } = await requireWorkspace("operator");
  try {
    const documentType = value(form, "document_type");
    const proof = await sampleProof(form, "document");
    if (!documentType || !proof) throw new ApiError(422, "Choose a sample document to upload.");
    await api(`/api/v1/operator/documents/${encodeURIComponent(documentType)}`, json(proof), token);
  } catch (error) {
    return errorState(error);
  }
  revalidatePath("/operator/documents");
  return { notice: "Document uploaded." };
}

export async function decideReview(_: FormState, form: FormData): Promise<FormState> {
  const { token } = await requireWorkspace("admin");
  const target = value(form, "target");
  if (target !== "station" && target !== "charger") return { error: "Choose a submission first." };
  try {
    await api(`/api/v1/admin/reviews/${target}/${value(form, "revision_id")}`, json({
      action: value(form, "decision"),
      reason: value(form, "reason"),
    }), token);
  } catch (error) {
    return errorState(error);
  }
  revalidatePath("/admin/reviews");
  redirect("/admin/reviews");
}

export async function saveDriverProfile(_: FormState, form: FormData): Promise<FormState> {
  const { token } = await requireWorkspace("driver");
  let hasVehicles: boolean;
  try {
    await api("/api/v1/driver/profile", {
      method: "PATCH", body: JSON.stringify({ display_name: value(form, "display_name"), email: value(form, "email") || null }),
    }, token);
    const vehicles = await api<Schema["VehicleSummary"][]>("/api/v1/driver/vehicles", {}, token);
    hasVehicles = vehicles.length > 0;
  } catch (error) {
    return errorState(error);
  }
  revalidatePath("/driver/profile");
  if (hasVehicles) return { notice: "Profile saved." };
  redirect("/driver/vehicles/new");
}

export async function addVehicle(_: FormState, form: FormData): Promise<FormState> {
  const { token } = await requireWorkspace("driver");
  let vehicle: Schema["VehicleSummary"];
  try {
    vehicle = await api<Schema["VehicleSummary"]>("/api/v1/driver/vehicles", json({
      make: value(form, "make"), model: value(form, "model"),
      registration_number: value(form, "registration_number"), battery_kwh: value(form, "battery_kwh"),
      connector_type: value(form, "connector_type"), max_ac_kw: value(form, "max_ac_kw") || null,
      max_dc_kw: value(form, "max_dc_kw") || null, is_default: form.has("is_default"),
    }), token);
  } catch (error) {
    return errorState(error);
  }
  revalidatePath("/driver/vehicles");
  redirect(`/driver/location?vehicle=${vehicle.id}`);
}

export async function holdBooking(_: FormState, form: FormData): Promise<FormState> {
  const { token } = await requireWorkspace("driver");
  let booking: Schema["BookingView"];
  try {
    booking = await api<Schema["BookingView"]>("/api/v1/driver/bookings", json({
      charger_id: value(form, "charger_id"), vehicle_id: value(form, "vehicle_id"),
      starts_at: value(form, "starts_at"), request_id: value(form, "request_id"),
    }), token);
  } catch (error) {
    return errorState(error);
  }
  revalidatePath("/driver/bookings");
  redirect(`/driver/bookings/${booking.id}`);
}

export async function testPayment(_: FormState, form: FormData): Promise<FormState> {
  const { token } = await requireWorkspace("driver");
  const bookingId = value(form, "booking_id");
  try {
    const response = await api<Schema["TestPaymentView"]>(`/api/v1/driver/bookings/${bookingId}/test-payment`, json({
      result: value(form, "result"),
      request_id: value(form, "result") === "success" ? value(form, "request_id") : randomUUID(),
    }), token);
    if (response.attempt_status === "declined") return { error: "Test payment declined. You can retry before the hold expires." };
  } catch (error) {
    revalidatePath(`/driver/bookings/${bookingId}`);
    return errorState(error);
  }
  revalidatePath("/driver/bookings");
  revalidatePath(`/driver/bookings/${bookingId}`);
  redirect(`/driver/bookings/${bookingId}`);
}
