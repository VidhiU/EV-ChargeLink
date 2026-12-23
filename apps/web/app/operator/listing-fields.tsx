import { amenities } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";
import { defaultMapTileUrl } from "@/lib/map-style";
import { StationLocationPicker } from "./location-picker";
import { SampleDocumentField } from "./sample-document-field";
import { GalleryFields } from "./gallery-fields";

export function StationFields({ station, draft, offerProof, basePhotos, removedPhotoSlots }: {
  station?: Schema["StationSummary"];
  draft?: Schema["DraftStationView"];
  offerProof: boolean;
  basePhotos?: Schema["GalleryPhoto"][];
  removedPhotoSlots?: number[];
}) {
  const values = draft ?? station;
  return (
    <>
      <label className="field-label">Station Name<input className="field" name="station_name" defaultValue={values?.name} maxLength={120} required /></label>
      <fieldset className="form-fields"><legend className="field-label">Station Type</legend>
        <div className="choice-grid two">
          <label><input type="radio" name="station_type" value="authorized" defaultChecked={values?.station_type !== "private"} /> Authorized Station</label>
          <label><input type="radio" name="station_type" value="private" defaultChecked={values?.station_type === "private"} /> Private Host</label>
        </div>
      </fieldset>
      <StationLocationPicker address={values?.address} publicArea={values?.public_area} latitude={values?.latitude}
        longitude={values?.longitude} tileUrl={process.env.MAP_TILE_URL || defaultMapTileUrl} />
      <fieldset className="form-fields"><legend className="field-label">Facilities Available</legend>
        <div className="choice-grid compact">
          {amenities.map((name) => <label key={name}><input type="checkbox" name="facilities" value={name} defaultChecked={values?.facilities?.includes(name)} />{name}</label>)}
        </div>
      </fieldset>
      <GalleryFields photos={basePhotos ?? station?.photos} draftPhotos={draft?.photos} removedSlots={removedPhotoSlots} />
      {offerProof && <fieldset className="form-fields"><legend className="field-label">Station verification documents</legend>
        <SampleDocumentField title="Charging setup photo (sample)" documentType="setup_photo" saved={draft?.documents} />
        <SampleDocumentField title="Installation photo (sample)" documentType="installation_photo" saved={draft?.documents} />
        <p className="muted">Both samples are needed for automatic demo verification.</p>
      </fieldset>}
    </>
  );
}
