"use client";

import { useId, useState } from "react";

const weekdays = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const everyDay = weekdays.map((_, day) => day);
const presets = [
  { label: "Daily", days: everyDay },
  { label: "Weekdays", days: [0, 1, 2, 3, 4] },
  { label: "Weekend", days: [5, 6] },
];
const maxIntervals = 28;
const defaultSchedule = everyDay.map((weekday) => ({ weekday, opens_at: "08:00", closes_at: "20:00" }));

type Interval = { weekday: number; opens_at?: string; closes_at?: string | null };
type TimeRange = { key: string; days: number[]; opens: string; closes: string };

function groupSchedule(schedule?: Interval[]): TimeRange[] {
  const groups: TimeRange[] = [];
  for (const interval of schedule?.length ? schedule : defaultSchedule) {
    const opens = interval.opens_at?.slice(0, 5) ?? "";
    const closes = interval.closes_at?.slice(0, 5) || "00:00";
    const group = groups.find((item) => item.opens === opens && item.closes === closes && !item.days.includes(interval.weekday));
    if (group) group.days.push(interval.weekday);
    else groups.push({ key: String(groups.length), days: [interval.weekday], opens, closes });
  }
  return groups;
}

function sameDays(left: number[], right: number[]) {
  return left.length === right.length && right.every((day) => left.includes(day));
}

function scheduleError(ranges: TimeRange[]) {
  const hoursByDay = weekdays.map(() => [] as { start: number; end: number }[]);
  for (const [index, range] of ranges.entries()) {
    if (!range.opens) return `Enter the opening time for interval ${index + 1}.`;
    const [hour, minute] = range.opens.split(":").map(Number);
    const [closingHour, closingMinute] = (range.closes || "00:00").split(":").map(Number);
    const start = hour * 60 + minute;
    const end = closingHour * 60 + closingMinute || 24 * 60;
    if (Math.ceil(start / 60) * 60 + 60 > end) {
      return `Interval ${index + 1} needs at least one full hour starting on the hour.`;
    }
    for (const day of range.days) hoursByDay[day].push({ start, end });
  }
  for (const [day, hours] of hoursByDay.entries()) {
    hours.sort((left, right) => left.start - right.start);
    if (hours.some((interval, index) => index > 0 && hours[index - 1].end > interval.start)) {
      return `Operating intervals overlap on ${weekdays[day]}.`;
    }
  }
}

export function ScheduleFields({ schedule, prefix = "" }: { schedule?: Interval[]; prefix?: string }) {
  const fieldId = useId();
  const [ranges, setRanges] = useState(() => groupSchedule(schedule));
  const warning = scheduleError(ranges);
  const intervalCount = ranges.reduce((total, range) => total + range.days.length, 0);
  const openDays = new Set(ranges.flatMap((range) => range.days));

  function updateRange(key: string, change: Partial<Omit<TimeRange, "key">>) {
    setRanges((current) => current.map((range) => range.key === key ? { ...range, ...change } : range));
  }

  function addRange() {
    const key = crypto.randomUUID();
    setRanges((current) => {
      const remaining = maxIntervals - current.reduce((total, range) => total + range.days.length, 0);
      if (remaining <= 0) return current;
      const assigned = new Set(current.flatMap((range) => range.days));
      const nextDay = everyDay.find((day) => !assigned.has(day));
      const days = nextDay !== undefined ? [nextDay] : current[current.length - 1].days.slice(0, remaining);
      return [...current, { key, days, opens: nextDay !== undefined ? "08:00" : "", closes: nextDay !== undefined ? "20:00" : "00:00" }];
    });
  }

  return (
    <fieldset className="form-fields schedule-fields" tabIndex={-1} data-schedule-error={warning}
      aria-describedby={warning ? `${fieldId}-warning` : undefined}>
      <legend className="field-label">Operating hours <span className="schedule-zone">IST</span></legend>
      <div className="schedule-panel">
        {ranges.map((range, index) => {
          const availableDays = maxIntervals - intervalCount + range.days.length;
          const label = presets.find((preset) => sameDays(range.days, preset.days))?.label ??
            (range.days.length === 1 ? weekdays[range.days[0]] : `${range.days.length} selected days`);
          const inputBase = `${fieldId}-${range.key}`;
          const midnight = !range.closes || range.closes === "00:00";
          return <div className="schedule-range" key={range.key} role="group" aria-label={`Interval ${index + 1}`}>
            <div className="schedule-range-heading">
              <strong>{label}</strong>
              {ranges.length > 1 && <button className="schedule-remove" type="button" aria-label={`Remove interval ${index + 1}`}
                title="Remove interval" onClick={() => setRanges((current) => current.filter((item) => item.key !== range.key))}>×</button>}
            </div>
            <div className="schedule-range-controls">
              <div className="schedule-day-picker">
                <div className="schedule-label-row">
                  <span className="field-label">Repeat on</span>
                  <div className="schedule-presets" aria-label={`Day presets for interval ${index + 1}`}>
                    {presets.map((preset) => <button key={preset.label} type="button" aria-pressed={sameDays(range.days, preset.days)}
                      disabled={preset.days.length > availableDays} onClick={() => updateRange(range.key, { days: [...preset.days] })}>{preset.label}</button>)}
                  </div>
                </div>
                <div className="schedule-days" role="group" aria-label={`Days for interval ${index + 1}`}>
                  {weekdays.map((name, day) => {
                    const selected = range.days.includes(day);
                    return <button key={day} type="button" aria-label={name} aria-pressed={selected}
                      disabled={selected ? range.days.length === 1 : intervalCount >= maxIntervals}
                      onClick={() => updateRange(range.key, { days: selected ? range.days.filter((item) => item !== day) : [...range.days, day] })}>
                      {name.slice(0, 3)}
                    </button>;
                  })}
                </div>
              </div>
              <div className="schedule-time-pair">
                <label className="field-label" htmlFor={`${inputBase}-opens`}>Opens
                  <input className="field" id={`${inputBase}-opens`} type="time" value={range.opens} required
                    onChange={(event) => updateRange(range.key, { opens: event.target.value })} />
                </label>
                <div className="schedule-closing-time">
                  <div className="schedule-label-row"><label className="field-label" htmlFor={`${inputBase}-closes`}>Closes</label>
                    <button type="button" className="schedule-midnight" aria-pressed={midnight}
                      onClick={() => updateRange(range.key, { closes: "00:00" })}>Midnight</button></div>
                  <input className="field" id={`${inputBase}-closes`} type="time" value={range.closes}
                    onChange={(event) => updateRange(range.key, { closes: event.target.value })} />
                  {midnight && <span className="schedule-midnight-note">Next day</span>}
                </div>
              </div>
            </div>
            {range.days.map((day) => {
              const key = `${range.key}-${day}`;
              return <span key={day} hidden>
                <input type="hidden" name={`${prefix}period_id`} value={key} />
                <input type="hidden" name={`${prefix}weekday_${key}`} value={day} />
                <input type="hidden" name={`${prefix}opens_${key}`} value={range.opens} />
                <input type="hidden" name={`${prefix}closes_${key}`} value={midnight ? "" : range.closes} />
              </span>;
            })}
          </div>;
        })}
        <div className="schedule-footer">
          <button type="button" className="schedule-add" disabled={intervalCount >= maxIntervals} onClick={addRange}>
            <span aria-hidden="true">+</span> Add interval
          </button>
          <span className="schedule-summary" aria-live="polite">{openDays.size === 7 ? "Open every day" : `${openDays.size} days open · ${7 - openDays.size} closed`}
            {intervalCount >= maxIntervals && " · Weekly interval limit reached"}</span>
        </div>
        {warning && <p id={`${fieldId}-warning`} className="form-error" role="status">{warning}</p>}
      </div>
    </fieldset>
  );
}
