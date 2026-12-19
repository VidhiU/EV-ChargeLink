"use server";

import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { api, ApiError, requireWorkspace, sessionCookie } from "@/lib/api";
import type { SessionStarted, SignInState } from "@/lib/contracts";
import { driverLocationCookie, validPosition } from "@/lib/driver-location";

async function storeSession(session: SessionStarted) {
  const jar = await cookies();
  jar.delete(driverLocationCookie);
  jar.set(sessionCookie, session.token, {
    httpOnly: true,
    sameSite: "lax",
    secure: process.env.COOKIE_SECURE !== "false",
    path: "/",
    expires: new Date(session.expires_at),
  });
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
