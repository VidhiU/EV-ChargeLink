"use server";

import { cookies, headers } from "next/headers";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { api, ApiError, getSession, requireWorkspace, sessionCookie } from "@/lib/api";
import type { SessionStarted, SignInState } from "@/lib/contracts";
import { driverLocationCookie, validPosition } from "@/lib/driver-location";
import type { FormState } from "./workflow-form";

async function storeSession(session: SessionStarted, resetLocation = true) {
  const jar = await cookies();
  if (resetLocation) jar.delete(driverLocationCookie);
  jar.set(sessionCookie, session.token, {
    httpOnly: true,
    sameSite: "lax",
    secure: process.env.COOKIE_SECURE !== "false",
    path: "/",
    expires: new Date(session.expires_at),
  });
}

async function browserHeaders() {
  return { "User-Agent": (await headers()).get("user-agent") ?? "ChargeLink" };
}

export async function saveDriverLocation(latitude: number, longitude: number) {
  const { account } = await requireWorkspace("driver");
  if (!validPosition({ latitude, longitude })) return false;
  (await cookies()).set(driverLocationCookie, JSON.stringify({
    accountId: account.id,
    latitude: Number(latitude.toFixed(3)), longitude: Number(longitude.toFixed(3)),
  }), {
    httpOnly: true,
    sameSite: "lax",
    secure: process.env.COOKIE_SECURE !== "false",
    path: "/",
  });
  return true;
}

function signInError(error: unknown): string {
  return error instanceof ApiError && error.status < 500
    ? error.message
    : "ChargeLink is temporarily unavailable. Try again in a moment.";
}

export async function driverSignup(_: SignInState, form: FormData): Promise<SignInState> {
  const password = form.get("password");
  if (typeof password !== "string" || password !== form.get("confirm_password")) {
    return { error: "Passwords must match." };
  }
  try {
    const session = await api<SessionStarted>("/api/v1/auth/driver/signup", {
      method: "POST",
      headers: await browserHeaders(),
      body: JSON.stringify({ display_name: form.get("display_name"), email: form.get("email"), password }),
    });
    await storeSession(session);
  } catch (error) {
    return { error: signInError(error) };
  }
  redirect("/driver/profile");
}

export async function passwordSignIn(_: SignInState, form: FormData): Promise<SignInState> {
  let session: SessionStarted;
  try {
    session = await api<SessionStarted>("/api/v1/auth/password", {
      method: "POST",
      headers: await browserHeaders(),
      body: JSON.stringify({
        role: form.get("role"),
        email: form.get("email"),
        password: form.get("password"),
      }),
    });
    await storeSession(session);
  } catch (error) {
    return { error: signInError(error) };
  }
  redirect(`/${session.account.role}`);
}

export async function demoOperatorSignup(_: SignInState, form: FormData): Promise<SignInState> {
  try {
    const session = await api<SessionStarted>("/api/v1/auth/operator/signup", {
      method: "POST",
      headers: await browserHeaders(),
      body: JSON.stringify({
        display_name: form.get("display_name"), company: form.get("company"),
        operator_type: form.get("operator_type"), email: form.get("email"), password: form.get("password"),
        phone: String(form.get("phone") ?? "").trim() || null, payout_destination: form.get("payout_destination"),
      }),
    });
    await storeSession(session);
  } catch (error) {
    return { error: signInError(error) };
  }
  redirect("/operator");
}

export async function accountSecurityAction(_: FormState, form: FormData): Promise<FormState> {
  const session = await getSession();
  if (!session) return { error: "Sign in again to manage account security." };
  const action = form.get("action");
  const path = `/${session.account.role}/profile`;
  try {
    if (action === "request-email-verification") {
      const result = await api<{ message: string }>("/api/v1/auth/email/verification/request", { method: "POST" }, session.token);
      revalidatePath(path);
      return { notice: result.message };
    }
    if (action === "change-password") {
      const password = form.get("new_password");
      if (typeof password !== "string" || password !== form.get("confirm_password")) {
        return { error: "The new passwords must match." };
      }
      const updated = await api<SessionStarted>("/api/v1/auth/password/change", {
        method: "POST", body: JSON.stringify({ current_password: form.get("current_password"), new_password: password }),
      }, session.token);
      await storeSession(updated, false);
      revalidatePath(path);
      return { notice: "Password updated. Other sessions were signed out." };
    }
    if (action === "revoke-session") {
      const id = String(form.get("session_id") ?? "");
      if (!/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(id)) return { error: "Choose a valid session." };
      await api(`/api/v1/auth/sessions/${id}`, { method: "DELETE" }, session.token);
      revalidatePath(path);
      return { notice: "Session signed out." };
    }
    if (action !== "revoke-all") return { error: "Choose a security action." };
    await api("/api/v1/auth/sessions", { method: "DELETE" }, session.token);
  } catch (error) {
    return { error: signInError(error) };
  }
  const jar = await cookies();
  jar.delete(sessionCookie);
  jar.delete(driverLocationCookie);
  redirect(`/?role=${session.account.role}`);
}

export async function requestPasswordReset(_: FormState, form: FormData): Promise<FormState> {
  try {
    const result = await api<{ message: string }>("/api/v1/auth/password/reset/request", {
      method: "POST", body: JSON.stringify({ role: form.get("role"), email: form.get("email") }),
    });
    return { notice: result.message };
  } catch (error) {
    return { error: error instanceof ApiError && error.status === 503 ? error.message : signInError(error) };
  }
}

export async function confirmAccountEmail(_: FormState, form: FormData): Promise<FormState> {
  try {
    await api("/api/v1/auth/email/verification/confirm", {
      method: "POST", body: JSON.stringify({ token: form.get("token") }),
    });
    revalidatePath("/driver/profile");
    revalidatePath("/operator/profile");
    revalidatePath("/admin/profile");
    return { notice: "Your email address is verified." };
  } catch (error) {
    return { error: error instanceof ApiError && error.status === 503 ? error.message : signInError(error) };
  }
}

export async function resetAccountPassword(_: FormState, form: FormData): Promise<FormState> {
  const password = form.get("new_password");
  if (typeof password !== "string" || password !== form.get("confirm_password")) return { error: "The new passwords must match." };
  try {
    await api("/api/v1/auth/password/reset", {
      method: "POST", body: JSON.stringify({ token: form.get("token"), new_password: password }),
    });
    return { notice: "Password reset. Sign in using your new password." };
  } catch (error) {
    return { error: error instanceof ApiError && error.status === 503 ? error.message : signInError(error) };
  }
}

export async function signOut() {
  const jar = await cookies();
  jar.delete(driverLocationCookie);
  const token = jar.get(sessionCookie)?.value;
  if (token) {
    try {
      await api<void>("/api/v1/auth/session", { method: "DELETE" }, token);
    } catch (error) {
      console.error("ChargeLink could not revoke the session.", error);
    }
    jar.delete(sessionCookie);
  }
  redirect("/");
}
