import { amenities, connectors } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";
import { ScheduleFields } from "./schedule-fields";

export function StationFields({ station, offerProof }: { station?: Schema["StationSummary"]; offerProof: boolean }) {
  return (
    <>
      <label className="field-label">Station Name<input className="field" name="station_name" defaultValue={station?.name} maxLength={120} required /></label>
      <fieldset className="form-fields"><legend className="field-label">Station Type</legend>
        <div className="choice-grid two">
          <label><input type="radio" name="station_type" value="authorized" defaultChecked={station?.station_type !== "private"} /> Authorized Station</label>
          <label><input type="radio" name="station_type" value="private" defaultChecked={station?.station_type === "private"} /> Private Host</label>
        </div>
      </fieldset>
      <label className="field-label">Street Address<input className="field" name="address" defaultValue={station?.address} maxLength={300} required /></label>
      <label className="field-label">Public Area<input className="field" name="public_area" defaultValue={station?.public_area ?? ""} maxLength={120} placeholder="Kothrud, Pune" required /></label>
      <div className="form-grid">
        <label className="field-label">Latitude<input className="field" name="latitude" defaultValue={station?.latitude} type="number" step="0.000001" min="-90" max="90" required /></label>
        <label className="field-label">Longitude<input className="field" name="longitude" defaultValue={station?.longitude} type="number" step="0.000001" min="-180" max="180" required /></label>
      </div>
      <fieldset className="form-fields"><legend className="field-label">Facilities Available</legend>
        <div className="choice-grid compact">
          {amenities.map((name) => <label key={name}><input type="checkbox" name="facilities" value={name} defaultChecked={station?.facilities.includes(name)} />{name}</label>)}
        </div>
      </fieldset>
      {offerProof && <fieldset className="form-fields"><legend className="field-label">Station verification documents</legend>
        <label className="field-label">Charging setup photo (sample)<input className="field" type="file" name="setup_photo" /></label>
        <label className="field-label">Installation photo (sample)<input className="field" type="file" name="installation_photo" /></label>
        <p className="muted">Both samples are needed for automatic demo verification.</p>
      </fieldset>}
    </>
  );
}

export function ChargerFields({ charger, offerProof }: { charger?: Schema["ChargerSummary"]; offerProof: boolean }) {
  return (
    <>
      <div className="form-grid">
        <label className="field-label">Charger Type<select className="field" name="charger_type" defaultValue={charger?.charger_type ?? "DC"}><option>DC</option><option>AC</option></select></label>
        <label className="field-label">Connector Type<select className="field" name="connector_type" defaultValue={charger?.connector_type ?? "CCS2"}>
          {connectors.map((connector) => <option key={connector}>{connector}</option>)}
        </select></label>
        <label className="field-label">Rated Power (kW)<input className="field" name="power_kw" type="number" step=".01" min=".01" defaultValue={charger?.power_kw} required /></label>
        <label className="field-label">Hourly Rate (₹)<input className="field" name="price" type="number" step=".01" min=".01" defaultValue={charger ? charger.price_per_hour_paise / 100 : undefined} required /></label>
      </div>
      <ScheduleFields schedule={charger?.schedule} />
      {offerProof && <fieldset className="form-fields"><legend className="field-label">Charger verification documents</legend>
        <label className="field-label">Charger specification or datasheet (sample)<input className="field" type="file" name="charger_datasheet" /></label>
        <label className="field-label">Charger and connector photo (sample)<input className="field" type="file" name="charger_photo" /></label>
        <p className="muted">Both samples are needed for automatic demo verification.</p>
      </fieldset>}
    </>
  );
}
