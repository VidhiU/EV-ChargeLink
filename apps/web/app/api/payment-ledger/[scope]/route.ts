import { apiBase, getSession } from "@/lib/api";

export async function GET(request: Request, { params }: { params: Promise<{ scope: string }> }) {
  const { scope } = await params;
  if (scope !== "operator" && scope !== "admin") return new Response(null, { status: 404 });
  const session = await getSession();
  if (!session || session.account.role !== scope) return new Response(null, { status: 404 });

  const endpoint = scope === "admin" ? "/admin/payments/export" : "/operator/wallet/entries/export";
  const upstream = await fetch(`${apiBase}/api/v1${endpoint}${new URL(request.url).search}`, {
    headers: { Authorization: `Bearer ${session.token}` },
    cache: "no-store",
    signal: request.signal,
  });
  if (!upstream.ok) return new Response(null, { status: upstream.status });

  return new Response(upstream.body, { headers: {
    "Content-Type": "text/csv; charset=utf-8",
    "Content-Disposition": upstream.headers.get("Content-Disposition") ?? "attachment",
    "Cache-Control": "private, no-store",
    "X-Content-Type-Options": "nosniff",
  } });
}
