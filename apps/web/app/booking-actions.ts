"use server";

import { randomUUID } from "node:crypto";
import { redirect } from "next/navigation";
import { revalidatePath } from "next/cache";
import { api, ApiError, requireWorkspace } from "@/lib/api";
import type { Schema } from "@/lib/contracts";
import { maxSubmissionChargers } from "@/lib/booking-ui";
import type { FormState } from "./workflow-form";
import { sampleFileError, sampleFileLimit, sampleFileLimitLabel } from "@/lib/uploads";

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
  if (file.size > sampleFileLimit) throw new ApiError(422, `Use files no larger than ${sampleFileLimitLabel} each.`);
  return { filename: file.name, base64: Buffer.from(await file.arrayBuffer()).toString("base64") };
}

async function categorizedDocuments(form: FormData, types: readonly string[], prefix = "") {
  const documents = await Promise.all(types.map(async (document_type) => {
    const proof = await sampleProof(form, `${prefix}${document_type}`);
    return proof ? { ...proof, document_type } : undefined;
  }));
  return documents.filter((document) => document !== undefined);
}

async function stationData(form: FormData) {
  const photos = await Promise.all([1, 2, 3, 4].map(async (slot) => {
    const photo = await sampleProof(form, `gallery_photo_${slot}`);
    return photo ? { ...photo, slot } : undefined;
  }));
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
    photos: photos.filter((photo) => photo !== undefined),
    remove_photo_slots: form.getAll("remove_photo_slot").map(Number),
  };
}

async function chargerFormData(form: FormData, prefix = "") {
  const intervals = form.getAll(`${prefix}period_id`).map((id) => ({
    weekday: Number(value(form, `${prefix}weekday_${id}`)),
    opens_at: value(form, `${prefix}opens_${id}`),
    closes_at: value(form, `${prefix}closes_${id}`) || null,
  }));
  return {
    charger_type: value(form, `${prefix}charger_type`),
    connector_type: value(form, `${prefix}connector_type`),
    power_kw: value(form, `${prefix}power_kw`),
    price: value(form, `${prefix}price`),
    schedule: intervals,
    proof: await sampleProof(form, `${prefix}charger_proof`),
    documents: await categorizedDocuments(form, ["charger_datasheet", "charger_photo"], prefix),
  };
}

async function chargerData(form: FormData, prefix = "") {
  const { price, ...data } = await chargerFormData(form, prefix);
  return { ...data, price_per_hour_paise: pricePaise(price) };
}

function chargerKeys(form: FormData) {
  const keys = form.getAll("charger_key").map(String);
  if (keys.length > maxSubmissionChargers || new Set(keys).size !== keys.length || keys.some((key) => !/^[a-zA-Z0-9-]+$/.test(key))) {
    throw new ApiError(422, "Add between one and ten distinct chargers per submission.");
  }
  return keys;
}

async function chargerBatchData(form: FormData) {
  const keys = chargerKeys(form);
  if (!keys.length) return [await chargerData(form)];
  return Promise.all(keys.map((key) => chargerData(form, `charger_${key}_`)));
}

async function chargerDraftFields(form: FormData, prefix = "") {
  return { ...await chargerFormData(form, prefix), remove_documents: form.getAll(`${prefix}remove_document`).map(String) };
}

async function chargerDraftData(form: FormData) {
  const keys = chargerKeys(form);
  const version = value(form, "draft_version");
  return {
    version: version ? Number(version) : undefined,
    chargers: await Promise.all(keys.map(async (key) => ({ key, ...await chargerDraftFields(form, `charger_${key}_`) }))),
  };
}

async function stationDraftFields(form: FormData) {
  return { ...await stationData(form), remove_documents: form.getAll("remove_document").map(String) };
}

async function draftData(form: FormData) {
  return {
    ...await chargerDraftData(form),
    station: await stationDraftFields(form),
  };
}

export async function findStationAddress(query: string): Promise<{ results: Schema["AddressMatch"][]; error?: string }> {
  const { token } = await requireWorkspace("operator");
  try {
    const results = await api<Schema["AddressMatch"][]>("/api/v1/operator/geocode", json({ query }), token);
    return { results };
  } catch (error) {
    return { results: [], error: error instanceof ApiError && error.status < 500
      ? error.message : "Address search is unavailable. Choose a map pin or enter coordinates manually." };
  }
}

export async function findDriverPlaces(query: string): Promise<{ results: Schema["PlaceMatch"][]; error?: string }> {
  const { token } = await requireWorkspace("driver");
  try {
    const results = await api<Schema["PlaceMatch"][]>("/api/v1/driver/geocode", json({ query }), token);
    return { results };
  } catch (error) {
    return { results: [], error: error instanceof ApiError && error.status === 429
      ? "Place search is busy. Try again in a moment." : "Place suggestions are temporarily unavailable. Try again or search station names." };
  }
}

export async function submitStation(_: FormState, form: FormData): Promise<FormState> {
  const { token } = await requireWorkspace("operator");
  const draftId = value(form, "draft_id");
  let destination = "/operator";
  try {
    const uploadError = sampleFileError(form);
    if (uploadError) throw new ApiError(422, uploadError);
    if (value(form, "intent") === "draft") {
      const data = await draftData(form);
      const draft = draftId
        ? await api<Schema["DraftView"]>(`/api/v1/operator/station-drafts/${draftId}`, { method: "PUT", body: JSON.stringify(data) }, token)
        : await api<Schema["DraftView"]>("/api/v1/operator/station-drafts", json(data), token);
      destination = `/operator/stations/new?draft=${draft.id}`;
    } else if (draftId) {
      await api<Schema["SubmissionResult"]>(`/api/v1/operator/station-drafts/${draftId}/submit`, json(await draftData(form)), token);
    } else {
      await api<Schema["SubmissionResult"]>("/api/v1/operator/stations", json({
        station: await stationData(form), chargers: await chargerBatchData(form),
      }), token);
    }
  } catch (error) {
    return errorState(error);
  }
  revalidatePath("/operator");
  redirect(destination);
}

export async function discardStationDraft(_: FormState, form: FormData): Promise<FormState> {
  const { token } = await requireWorkspace("operator");
  try {
    const draft = value(form, "draft_id");
    const version = value(form, "draft_version");
    await api(`/api/v1/operator/station-drafts/${draft}?version=${encodeURIComponent(version)}`, { method: "DELETE" }, token);
  } catch (error) {
    return errorState(error);
  }
  revalidatePath("/operator");
  redirect("/operator");
}

export async function submitListingChange(_: FormState, form: FormData): Promise<FormState> {
  const { token } = await requireWorkspace("operator");
  const station = encodeURIComponent(value(form, "station_id"));
  const charger = encodeURIComponent(value(form, "charger_id"));
  const draft = encodeURIComponent(value(form, "charger_draft_id"));
  const kind = value(form, "kind");
  const stationPath = `/operator/stations/${station}`;
  const draftPath = `/api/v1/operator/stations/${station}/charger-drafts` as const;
  let destination = stationPath;
  try {
    const uploadError = sampleFileError(form);
    if (uploadError) throw new ApiError(422, uploadError);
    if (kind === "station" || charger) {
      const stationChange = kind === "station";
      const revisionDraft = encodeURIComponent(value(form, stationChange ? "station_draft_id" : "charger_revision_draft_id"));
      const listingPath = stationChange ? `/api/v1/operator/stations/${station}` as const
        : `/api/v1/operator/stations/${station}/chargers/${charger}` as const;
      const revisionDrafts = `${listingPath}/revision-drafts` as const;
      const saveDraft = value(form, "intent") === "draft";
      if (saveDraft || revisionDraft) {
        const version = value(form, "draft_version");
        const data = {
          version: version ? Number(version) : undefined,
          base_revision_id: value(form, "base_revision_id"),
          ...(stationChange ? { station: await stationDraftFields(form) } : { charger: await chargerDraftFields(form) }),
        };
        if (saveDraft) {
          const saved = revisionDraft
            ? await api<{ id: string }>(`${revisionDrafts}/${revisionDraft}`, { method: "PUT", body: JSON.stringify(data) }, token)
            : await api<{ id: string }>(revisionDrafts, json(data), token);
          destination = stationChange ? `${stationPath}?station_draft=${saved.id}#station-changes`
            : `${stationPath}?charger_edit_draft=${saved.id}#charger-${charger}`;
        } else {
          await api(`${revisionDrafts}/${revisionDraft}/submit`, json(data), token);
        }
      } else {
        await api(`${listingPath}/revisions`, json(stationChange ? await stationData(form) : await chargerData(form)), token);
      }
    } else if (value(form, "intent") === "draft") {
      const data = await chargerDraftData(form);
      const saved = draft
        ? await api<Schema["ChargerDraftView"]>(`${draftPath}/${draft}`, { method: "PUT", body: JSON.stringify(data) }, token)
        : await api<Schema["ChargerDraftView"]>(draftPath, json(data), token);
      destination = `${stationPath}?charger_draft=${saved.id}#add-chargers`;
    } else if (draft) {
      await api(`${draftPath}/${draft}/submit`, json(await chargerDraftData(form)), token);
    } else {
      await api(`/api/v1/operator/stations/${station}/chargers/batch`, json({ chargers: await chargerBatchData(form) }), token);
    }
  } catch (error) {
    return errorState(error);
  }
  revalidatePath("/operator");
  revalidatePath(stationPath);
  redirect(destination);
}

export async function discardStationRevisionDraft(_: FormState, form: FormData): Promise<FormState> {
  const { token } = await requireWorkspace("operator");
  const station = encodeURIComponent(value(form, "station_id"));
  const draft = encodeURIComponent(value(form, "station_draft_id"));
  const version = encodeURIComponent(value(form, "draft_version"));
  try {
    await api(`/api/v1/operator/stations/${station}/revision-drafts/${draft}?version=${version}`, { method: "DELETE" }, token);
  } catch (error) {
    return errorState(error);
  }
  const path = `/operator/stations/${station}`;
  revalidatePath(path);
  redirect(`${path}#station-revision-drafts`);
}

export async function discardChargerRevisionDraft(_: FormState, form: FormData): Promise<FormState> {
  const { token } = await requireWorkspace("operator");
  const station = encodeURIComponent(value(form, "station_id"));
  const charger = encodeURIComponent(value(form, "charger_id"));
  const draft = encodeURIComponent(value(form, "charger_revision_draft_id"));
  const version = encodeURIComponent(value(form, "draft_version"));
  try {
    await api(`/api/v1/operator/stations/${station}/chargers/${charger}/revision-drafts/${draft}?version=${version}`, { method: "DELETE" }, token);
  } catch (error) {
    return errorState(error);
  }
  const path = `/operator/stations/${station}`;
  revalidatePath(path);
  redirect(`${path}#charger-${charger}`);
}

export async function discardChargerDraft(_: FormState, form: FormData): Promise<FormState> {
  const { token } = await requireWorkspace("operator");
  const station = encodeURIComponent(value(form, "station_id"));
  const draft = encodeURIComponent(value(form, "charger_draft_id"));
  const version = encodeURIComponent(value(form, "draft_version"));
  try {
    await api(`/api/v1/operator/stations/${station}/charger-drafts/${draft}?version=${version}`, { method: "DELETE" }, token);
  } catch (error) {
    return errorState(error);
  }
  const path = `/operator/stations/${station}`;
  revalidatePath(path);
  redirect(`${path}#charger-drafts`);
}

export async function uploadOperatorDocument(_: FormState, form: FormData): Promise<FormState> {
  const { token } = await requireWorkspace("operator");
  try {
    const documentType = value(form, "document_type");
    const proof = await sampleProof(form, "document");
    if (!documentType || !proof) throw new ApiError(422, "Choose a document to upload.");
    await api(`/api/v1/operator/documents/${encodeURIComponent(documentType)}`, json({
      ...proof, synthetic_confirmed: form.get("synthetic_confirmed") === "on",
    }), token);
  } catch (error) {
    return errorState(error);
  }
  revalidatePath("/operator/documents");
  revalidatePath("/operator");
  return { notice: "Document uploaded for verification." };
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

export async function checkReviewDocument(_: FormState, form: FormData): Promise<FormState> {
  const { token } = await requireWorkspace("admin");
  const target = value(form, "target");
  const [source, document_id] = value(form, "document").split(":");
  if ((target !== "station" && target !== "charger") || (source !== "profile" && source !== "listing") || !document_id) {
    return { error: "Choose a document from this submission." };
  }
  try {
    const result = await api<Schema["DocumentReview"]>(`/api/v1/admin/reviews/${target}/${encodeURIComponent(value(form, "revision_id"))}/document-ai`, json({
      source, document_id, synthetic_confirmed: form.get("synthetic_confirmed") === "on",
    }), token);
    revalidatePath("/admin/reviews");
    if (result.status === "failed") return { error: "Automatic verification could not be completed. See the result below." };
    return { notice: result.status === "running" ? "A review is already running. Refresh to see its status." : "AI check complete." };
  } catch (error) {
    if (error instanceof ApiError && error.status === 503) return { error: error.message };
    return errorState(error);
  }
}

export async function saveDriverProfile(_: FormState, form: FormData): Promise<FormState> {
  const { token } = await requireWorkspace("driver");
  let hasVehicles: boolean;
  try {
    await api("/api/v1/driver/profile", {
      method: "PATCH", body: JSON.stringify({ display_name: value(form, "display_name"), phone: value(form, "phone") || null }),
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
      request_id: value(form, "result") === "decline" ? randomUUID() : value(form, "request_id"),
    }), token);
    if (response.attempt_status === "declined") return { error: "Payment declined. You can retry before the hold expires." };
    if (response.attempt_status === "authorized") {
      revalidatePath(`/driver/bookings/${bookingId}`);
      return { notice: "Payment authorized. Waiting for confirmation." };
    }
  } catch (error) {
    revalidatePath(`/driver/bookings/${bookingId}`);
    return errorState(error);
  }
  revalidatePath("/driver/bookings");
  revalidatePath(`/driver/bookings/${bookingId}`);
  redirect(`/driver/bookings/${bookingId}`);
}

export async function startGatewayCheckout(bookingId: string): Promise<{ checkout?: Schema["CheckoutView"]; error?: string }> {
  const { token } = await requireWorkspace("driver");
  try {
    return { checkout: await api(`/api/v1/driver/bookings/${encodeURIComponent(bookingId)}/checkout`, { method: "POST" }, token) };
  } catch (error) {
    return errorState(error);
  }
}

export async function verifyGatewayCheckout(bookingId: string, payment: Schema["CheckoutConfirmation"]): Promise<FormState> {
  const { token } = await requireWorkspace("driver");
  try {
    const booking = await api<Schema["BookingView"]>(`/api/v1/driver/bookings/${encodeURIComponent(bookingId)}/checkout/verify`, json(payment), token);
    revalidatePath("/driver/bookings");
    revalidatePath(`/driver/bookings/${bookingId}`);
    return { notice: booking.status === "confirmed" ? "Payment received and reservation confirmed." : "Waiting for payment confirmation." };
  } catch (error) {
    return error instanceof ApiError && error.status === 503 ? { notice: "Waiting for payment confirmation." } : errorState(error);
  }
}
