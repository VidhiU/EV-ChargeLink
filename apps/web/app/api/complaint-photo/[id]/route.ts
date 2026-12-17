import { apiBase, getSession } from "@/lib/api";

export async function GET(_: Request, { params }: { params: Promise<{ id: string }> }) {
  const session = await getSession();
  const { id } = await params;
  if (!session || !/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(id)) return new Response(null, { status: 404 });
  const file = await fetch(`${apiBase}/api/v1/complaints/${id}/photo`, {
    headers: { Authorization: `Bearer ${session.token}` }, cache: "no-store",
  });
  if (!file.ok) return new Response(null, { status: file.status });
  return new Response(file.body, { headers: {
    "Content-Type": "application/octet-stream", "Content-Disposition": file.headers.get("Content-Disposition") ?? "attachment",
    "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
  } });
}
