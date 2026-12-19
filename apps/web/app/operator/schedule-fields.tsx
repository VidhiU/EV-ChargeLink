"use client";

import { useState } from "react";

const weekdays = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const defaultSchedule = weekdays.map((_, weekday) => ({ weekday, opens_at: "08:00", closes_at: "20:00" }));

export function ScheduleFields({ schedule, prefix = "" }: { schedule?: { weekday: number; opens_at?: string; closes_at?: string | null }[]; prefix?: string }) {
  const [periods, setPeriods] = useState(() => (schedule?.length ? schedule : defaultSchedule)
    .map((interval, index) => ({ ...interval, key: String(index) })));

  return (
    <fieldset className="form-fields schedule-fields">
      <legend className="field-label">Operating hours (IST)</legend>
      <p className="muted">Leave the closing time empty for midnight. Add another row for split hours.</p>
      {periods.map((period, index) => (
        <div className="schedule-row" key={period.key}>
          <input type="hidden" name={`${prefix}period_id`} value={period.key} />
          <label className="field-label">Day<select className="field" name={`${prefix}weekday_${period.key}`} defaultValue={period.weekday}>
            {weekdays.map((name, day) => <option key={name} value={day}>{name}</option>)}
          </select></label>
          <label className="field-label">Opens<input className="field" type="time" name={`${prefix}opens_${period.key}`} defaultValue={period.opens_at?.slice(0, 5) ?? ""} required /></label>
          <label className="field-label">Closes<input className="field" type="time" name={`${prefix}closes_${period.key}`} defaultValue={period.closes_at?.slice(0, 5) ?? ""} /></label>
          <button aria-label={`Remove interval ${index + 1}`} type="button" className="outline-button" disabled={periods.length === 1}
            onClick={() => setPeriods((rows) => rows.filter((row) => row.key !== period.key))}>Remove</button>
        </div>
      ))}
      <button type="button" className="outline-button" disabled={periods.length >= 28} onClick={() => setPeriods((rows) =>
        [...rows, { key: crypto.randomUUID(), weekday: 0, opens_at: "08:00", closes_at: "20:00" }]
      )}>Add interval</button>
    </fieldset>
  );
}
