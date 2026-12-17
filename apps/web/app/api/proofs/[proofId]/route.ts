import { apiBase, getSession } from "@/lib/api";

export async function GET(_: Request, context: { params: Promise<{ proofId: string }> }) {
  const session = await getSession();
  if (!session || session.account.role === "driver") return new Response(null, { status: 404 });
  const { proofId } = await context.params;
  if (!/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(proofId)) return new Response(null, { status: 404 });
  const upstream = await fetch(`${apiBase}/api/v1/listing-proofs/${proofId}`, {
    headers: { Authorization: `Bearer ${session.token}` }, cache: "no-store",
  });
  if (!upstream.ok) return new Response(null, { status: upstream.status });
  return new Response(upstream.body, { headers: {
    "Content-Type": "application/octet-stream",
    "Content-Disposition": upstream.headers.get("Content-Disposition") ?? "attachment",
    "Cache-Control": "private, no-store",
    "X-Content-Type-Options": "nosniff",
  } });
}
