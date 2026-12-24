import { apiBase, getSession } from "@/lib/api";

export async function GET(request: Request, { params }: { params: Promise<{ id: string; slot: string }> }) {
  const session = await getSession();
  const { id, slot } = await params;
  if (!session || !/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(id) || !/^[1-4]$/.test(slot)) {
    return new Response(null, { status: 404 });
  }
  const preview = new URL(request.url).searchParams.get("preview") === "true";
  const file = await fetch(`${apiBase}/api/v1/complaints/${id}/photos/${slot}?preview=${preview}`, {
    headers: { Authorization: `Bearer ${session.token}` }, cache: "no-store",
  });
  if (!file.ok) return new Response(null, { status: file.status });
  return new Response(file.body, { headers: {
    "Content-Type": preview ? "image/jpeg" : "application/octet-stream",
    "Content-Disposition": preview ? "inline" : file.headers.get("Content-Disposition") ?? "attachment",
    "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
  } });
}
