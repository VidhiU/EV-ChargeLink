import type { Schema } from "@/lib/contracts";

export function SampleDocumentField({ title, documentType, saved }: {
  title: string; documentType: string; saved?: Schema["DraftFileSummary"][];
}) {
  const previous = saved?.find((document) => document.document_type === documentType);
  return <div className="sample-document-field">
    <label className="field-label">{title}<input className="field" type="file" name={documentType} /></label>
    {previous && <div className="inline-form">
      <span className="muted">Saved document: {previous.filename}</span>
      <label className="checkbox-label"><input type="checkbox" name="remove_document" value={documentType} />Remove saved document</label>
    </div>}
  </div>;
}
