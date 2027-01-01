import type { Schema } from "@/lib/contracts";
import { GalleryPhotoPreview } from "@/app/gallery-photos";

export function GalleryFields({ photos = [], draftPhotos = [], removedSlots = [] }: {
  photos?: Schema["GalleryPhoto"][];
  draftPhotos?: Schema["DraftGalleryPhoto"][];
  removedSlots?: number[];
}) {
  return <fieldset className="form-fields">
    <legend className="field-label">Driver gallery photos</legend>
    <p className="muted">Add up to four JPEG, PNG or WebP photos (2 MB each). The first photo is the cover. Approved photos will be visible to drivers. Leave out documents, people, number plates and private street addresses.</p>
    <div className="gallery-field-grid">
      {[1, 2, 3, 4].map((slot) => {
        const current = photos.find((photo) => photo.slot === slot);
        const draft = draftPhotos.find((photo) => photo.slot === slot);
        const removed = removedSlots.includes(slot);
        return <div className="sample-document-field tinted-panel" key={slot}>
          {current && <GalleryPhotoPreview photo={current} />}
          {draft && <p className="muted">Saved photo {draft.filename}</p>}
          <label className="field-label">{slot === 1 ? "Cover photo" : `Photo ${slot}`}
            <input className="field" type="file" name={`gallery_photo_${slot}`} accept="image/jpeg,image/png,image/webp"
              title="Choose a JPEG, PNG or WebP gallery photo." />
          </label>
          {(current || draft || removed) && <label className="checkbox-label">
            <input type="checkbox" name="remove_photo_slot" value={slot} defaultChecked={removed} />Remove photo
          </label>}
        </div>;
      })}
    </div>
    <p className="muted">New images replace the selected photo. Gallery changes require admin review.</p>
  </fieldset>;
}
