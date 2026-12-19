"use client";

import { useState } from "react";
import { maxSubmissionChargers } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";
import { ChargerFields } from "./charger-fields";

export function ChargerBatchFields({ offerProof, drafts }: { offerProof: boolean; drafts?: Schema["DraftChargerView"][] }) {
  const [chargers, setChargers] = useState(() => drafts?.map((draft) => draft.key) ?? ["0"]);
  return (
    <div className="stack-list">
      {chargers.map((key, index) => <fieldset className="form-fields charger-batch-card" key={key}>
        <legend className="field-label">Charger {index + 1}</legend>
        <input type="hidden" name="charger_key" value={key} />
        <ChargerFields offerProof={offerProof} prefix={`charger_${key}_`} draft={drafts?.find((draft) => draft.key === key)} />
        {chargers.length > 1 && <button className="outline-button" type="button" onClick={() =>
          setChargers((rows) => rows.filter((row) => row !== key))}>Remove charger {index + 1}</button>}
      </fieldset>)}
      <div className="inline-form">
        <button className="outline-button" type="button" disabled={chargers.length >= maxSubmissionChargers} onClick={() =>
          setChargers((rows) => [...rows, crypto.randomUUID()])}>+ Add another charger</button>
        <span className="muted">{chargers.length} of {maxSubmissionChargers} chargers in this submission</span>
      </div>
    </div>
  );
}
