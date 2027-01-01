import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import type { paths } from "./api.generated";
import type { Identity, Role } from "./contracts";
import { displayCopy } from "./display-copy";

export const sessionCookie = "chargelink_session";
export const apiBase = process.env.API_URL ?? "http://127.0.0.1:8000";
type ResolvedPath<T> = T extends `${infer Head}{${string}}${infer Tail}`
  ? `${Head}${string}${ResolvedPath<Tail>}` : T;
type ApiPath = ResolvedPath<keyof paths>;

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(displayCopy(message));
  }
}

export async function api<T>(path: ApiPath | `${ApiPath}?${string}`, init: RequestInit = {}, token?: string): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body) headers.set("Content-Type", "application/json");
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const response = await fetch(`${apiBase}${path}`, { ...init, headers, cache: "no-store" });

  if (!response.ok) {
    const data: unknown = await response.json().catch(() => null);
    const detail = data && typeof data === "object" && "detail" in data ? data.detail : undefined;
    const validation = Array.isArray(detail) ? detail[0] : null;
    const message = validation && typeof validation.msg === "string"
      ? validation.msg.replace(/^Value error, /, "")
      : "Please check the details you entered.";
    throw new ApiError(response.status, typeof detail === "string" ? detail : message);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export async function getSession() {
  const token = (await cookies()).get(sessionCookie)?.value;
  if (!token) return null;
  try {
    const account = await api<Identity>("/api/v1/me", {}, token);
    return { account, token };
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) return null;
    throw error;
  }
}

export async function requireWorkspace(role: Role) {
  const session = await getSession();
  if (!session) redirect(`/?role=${role}`);
  if (session.account.role !== role) redirect(`/${session.account.role}`);
  return session;
}
