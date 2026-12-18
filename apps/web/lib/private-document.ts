import { apiBase, getSession } from "@/lib/api";

export async function privateDocumentDownload(collection: "listing-proofs" | "operator-documents", id: string) {
  const session = await getSession();
  if (!session || session.account.role === "driver" || !/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(id)) {
    return new Response(null, { status: 404 });
  }
  const upstream = await fetch(`${apiBase}/api/v1/${collection}/${id}`, {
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
