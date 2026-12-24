import Image from "next/image";
import type { Schema } from "@/lib/contracts";

export function ComplaintPhotos({ complaintId, photos }: { complaintId: string; photos: Schema["ComplaintPhotoSummary"][] }) {
  if (!photos.length) return null;
  return <div className="stack-list">
    <h3>Attachments ({photos.length})</h3>
    <ul className="gallery-preview-grid">
      {photos.map((photo) => {
        const src = `/api/complaint-photo/${complaintId}/${photo.slot}`;
        return <li key={photo.slot} className="gallery-photo-preview">
          {photo.has_preview && <a href={`${src}?preview=true`} target="_blank" rel="noopener noreferrer">
            <Image unoptimized src={`${src}?preview=true`} alt={`Complaint photo ${photo.slot}`} width={240} height={150} />
          </a>}
          <span className="muted">{photo.filename}</span>
          <a className="outline-button" href={src}>Download original</a>
        </li>;
      })}
    </ul>
  </div>;
}
