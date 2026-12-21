import Image from "next/image";
import type { Schema } from "@/lib/contracts";

export function GalleryPhotoPreview({ photo }: { photo: Schema["GalleryPhoto"] }) {
  const src = `/api/station-photos/${photo.id}`;
  return <a href={src} target="_blank" rel="noopener noreferrer" className="gallery-photo-preview">
    <Image unoptimized src={src} alt={`Gallery photo ${photo.slot}`} width={240} height={150} />
    <span className="muted">{photo.filename}</span>
  </a>;
}

export function GalleryPreviews({ photos }: { photos: Schema["GalleryPhoto"][] }) {
  return <div className="gallery-preview-grid">
    {photos.map((photo) => <GalleryPhotoPreview photo={photo} key={photo.id} />)}
  </div>;
}
