import { privateDocumentDownload } from "@/lib/private-document";

export async function GET(_: Request, context: { params: Promise<{ documentId: string }> }) {
  const { documentId } = await context.params;
  return privateDocumentDownload("operator-documents", documentId);
}
