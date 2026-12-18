"use server";

import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { api, ApiError, sessionCookie } from "@/lib/api";
import type { OtpStarted, SessionStarted, SignInState } from "@/lib/contracts";

async function storeSession(session: SessionStarted) {
  (await cookies()).set(sessionCookie, session.token, {
    httpOnly: true,
    sameSite: "lax",
    secure: process.env.COOKIE_SECURE !== "false",
    path: "/",
    expires: new Date(session.expires_at),
  });
}

function signInError(error: unknown): string {
  return error instanceof ApiError && error.status < 500
    ? error.message
    : "ChargeLink is temporarily unavailable. Try again in a moment.";
}

export async function startDriverSignIn(_: SignInState, form: FormData): Promise<SignInState> {
  try {
    const result = await api<OtpStarted>("/api/v1/auth/driver/otp", {
      method: "POST",
      body: JSON.stringify({ phone: form.get("phone") }),
    });
    return { challengeId: result.challenge_id };
  } catch (error) {
    return { error: signInError(error) };
  }
}

export async function verifyDriverSignIn(_: SignInState, form: FormData): Promise<SignInState> {
  try {
    const session = await api<SessionStarted>("/api/v1/auth/driver/verify", {
      method: "POST",
      body: JSON.stringify({ challenge_id: form.get("challengeId"), code: form.get("code") }),
    });
    await storeSession(session);
  } catch (error) {
    return { error: signInError(error) };
  }
  redirect("/driver");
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
