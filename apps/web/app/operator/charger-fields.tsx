import { connectors } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";
import { ScheduleFields } from "./schedule-fields";

export function ChargerFields({ charger, draft, prefix = "" }: {
  charger?: Schema["ChargerSummary"]; draft?: Schema["DraftChargerChangeView"]; prefix?: string;
}) {
  const values = draft ?? charger;
  const price = draft ? draft.price : charger ? charger.price_per_hour_paise / 100 : undefined;
  return (
    <>
      <div className="form-grid">
        <label className="field-label">Charger Type<select className="field" name={`${prefix}charger_type`} defaultValue={values?.charger_type ?? "DC"}><option>DC</option><option>AC</option></select></label>
        <label className="field-label">Connector Type<select className="field" name={`${prefix}connector_type`} defaultValue={values?.connector_type ?? "CCS2"}>
          {connectors.map((connector) => <option key={connector}>{connector}</option>)}
        </select></label>
        <label className="field-label">Rated Power (kW)<input className="field" name={`${prefix}power_kw`} type="number" step=".01" min=".01" max="99999.99" defaultValue={values?.power_kw} required /></label>
        <label className="field-label">Hourly Rate (₹)<input className="field" name={`${prefix}price`} type="number" step=".01" min=".01" max="1000000" defaultValue={price} required /></label>
      </div>
      <ScheduleFields schedule={values?.schedule} prefix={prefix} />
      {draft?.documents?.map((file) => <label className="checkbox-label" key={file.document_type}>
        <input type="checkbox" name={`${prefix}remove_document`} value={file.document_type} />
        Remove saved attachment · {file.filename}
      </label>)}
    </>
  );
}
