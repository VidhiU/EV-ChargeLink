"use server";

import { api, ApiError, getSession } from "@/lib/api";
import type { Schema } from "@/lib/contracts";

export async function checkPushSubscription(endpoint: string): Promise<{ subscribed: boolean; error?: string }> {
  const session = await getSession();
  if (!session) return { subscribed: false, error: "Sign in again to manage notifications." };
  try {
    return await api<Schema["PushStatus"]>("/api/v1/notifications/push/status", {
      method: "POST", body: JSON.stringify({ endpoint }),
    }, session.token);
  } catch {
    return { subscribed: false, error: "Could not check your notification settings." };
  }
}

export async function enablePushSubscription(payload: Schema["PushSubscriptionInput"]): Promise<{ error?: string; status?: number }> {
  const session = await getSession();
  if (!session) return { error: "Sign in again to enable notifications." };
  try {
    await api("/api/v1/notifications/push/subscription", { method: "PUT", body: JSON.stringify(payload) }, session.token);
    return {};
  } catch (error) {
    return error instanceof ApiError ? { error: error.message, status: error.status }
      : { error: "Could not enable browser notifications." };
  }
}

export async function disablePushSubscription(endpoint: string): Promise<{ error?: string }> {
  const session = await getSession();
  if (!session) return { error: "Sign in again to manage notifications." };
  try {
    await api("/api/v1/notifications/push/subscription", { method: "DELETE", body: JSON.stringify({ endpoint }) }, session.token);
    return {};
  } catch {
    return { error: "Could not disable browser notifications. Try again." };
  }
}
