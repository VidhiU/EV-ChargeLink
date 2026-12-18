import { privateDocumentDownload } from "@/lib/private-document";

export async function GET(_: Request, context: { params: Promise<{ proofId: string }> }) {
  const { proofId } = await context.params;
  return privateDocumentDownload("listing-proofs", proofId);
}
