export const contactPhonePattern = "[+][1-9][0-9]{7,14}";
export const operatorPhonePattern = "[+]919000001[0-9]{3}";

const labels: Record<string, string> = {
  display_name: "Full name",
  contact_name: "Contact name",
  company: "Business or host name",
  phone: "Contact number",
  operator_type: "Operator type",
  payout_destination: "Payout destination",
  registration_number: "Vehicle registration number",
  battery_kwh: "Battery capacity",
  max_ac_kw: "Maximum AC rate",
  max_dc_kw: "Maximum DC rate",
  connector_type: "Connector type",
  charger_type: "Charger type",
  power_kw: "Rated power",
  price_per_hour_paise: "Hourly rate",
  amount_paise: "Amount",
  minimum_withdrawal_paise: "Minimum withdrawal",
  name: "Station name",
  public_area: "Public area",
  opens_at: "Opening time",
  closes_at: "Closing time",
  schedule: "Operating hours",
  from_date: "From date",
  to_date: "Through date",
  q: "Search",
  base64: "Attachment",
};

function fieldLabel(name: string) {
  return labels[name] ?? name.replaceAll("_", " ").replace(/^[a-z]/, (letter) => letter.toUpperCase());
}

const directMessages: Record<string, string> = {
  missing: "Required.",
  string_type: "Enter text.",
  int_type: "Enter a whole number.",
  int_parsing: "Enter a whole number.",
  int_from_float: "Enter a whole number.",
  decimal_parsing: "Enter a number.",
  float_parsing: "Enter a number.",
  finite_number: "Enter a finite number.",
  date_from_datetime_parsing: "Enter a valid date.",
  date_parsing: "Enter a valid date.",
  time_parsing: "Enter a valid time.",
  datetime_from_date_parsing: "Enter a valid date and time.",
  uuid_parsing: "Choose a valid record.",
  literal_error: "Choose one of the available options.",
  bool_parsing: "Choose an available option.",
};

function validationIssue(value: unknown): string | undefined {
  if (typeof value !== "object" || value === null || !("msg" in value) || typeof value.msg !== "string") return;
  const location = "loc" in value && Array.isArray(value.loc) ? value.loc : [];
  const type = "type" in value && typeof value.type === "string" ? value.type : "";
  const name = location.findLast((part: unknown) => typeof part === "string" && !["body", "query", "path", "header"].includes(part));
  const index = location[location.indexOf("chargers") + 1];
  let label = typeof name === "string" ? fieldLabel(name) : "";
  if (location.includes("chargers") && typeof index === "number") {
    label = name === "chargers" ? `Charger ${index + 1}` : `Charger ${index + 1} · ${label}`;
  }
  const raw = value.msg.replace(/^Value error, /, "");
  let message = directMessages[type] ?? raw;
  if (type === "string_pattern_mismatch") {
    message = name === "phone"
      ? "Use + and the country code followed by digits. For operator registration use +919000001 followed by three digits."
      : "Use the format shown on the form.";
  } else if (type === "json_invalid") {
    return "The submitted data could not be read. Try again.";
  }
  if (label) return `${label} — ${message}`;
  return message;
}

export function apiValidationMessage(detail: unknown) {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const messages = [...new Set(detail.flatMap((issue: unknown) => validationIssue(issue) ?? []))];
    if (messages.length) {
      const summary = messages.slice(0, 5).join(" ");
      return messages.length > 5 ? `${summary} Check the remaining fields too.` : summary;
    }
  }
  return "Please check the details you entered.";
}

type Field = HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement;

function isField(control: EventTarget | null): control is Field {
  return control instanceof HTMLInputElement || control instanceof HTMLSelectElement || control instanceof HTMLTextAreaElement;
}

function controlLabel(control: Field): string {
  const label = control.dataset.fieldLabel || control.getAttribute("aria-label") || control.labels?.[0]?.textContent?.trim();
  // A wrapped select's textContent also includes its option labels.
  if (label && !(control instanceof HTMLSelectElement)) return label;
  return fieldLabel(control.name || "This field");
}

export function browserFieldError(control: EventTarget | null) {
  if (!isField(control)) return "Please check the highlighted field.";
  const message = control.validity.patternMismatch && control.title ? control.title : control.validationMessage;
  return `${controlLabel(control)} — ${message || "Please check this field."}`;
}

export function formInputError(form: HTMLFormElement, submitter: HTMLElement | null) {
  if (submitter?.hasAttribute("formnovalidate")) return;
  const empty = Array.from(form.elements).find((control): control is Field => isField(control) && control.willValidate &&
    control.required && (control instanceof HTMLTextAreaElement ||
      control instanceof HTMLInputElement && ["text", "search", "url", "tel", "email"].includes(control.type)) &&
    !control.value.trim());
  if (empty) {
    empty.focus();
    return `${controlLabel(empty)} — enter a value.`;
  }
  const data = new FormData(form);
  for (const input of form.querySelectorAll<HTMLInputElement>('input[type="file"]:not(:disabled)')) {
    const files = Array.from(input.files ?? []);
    const limit = Number(input.dataset.maxFiles);
    if (limit && files.length > limit) return `Choose up to ${limit} files for ${controlLabel(input).toLowerCase()}.`;
    const formats = input.accept.toLowerCase().split(",").map((format) => format.trim()).filter(Boolean);
    const invalid = formats.length && files.find((file) => !formats.some((format) => {
      if (format.startsWith(".")) return file.name.toLowerCase().endsWith(format);
      if (!file.type || file.type === "application/octet-stream") {
        const extension = { "image/jpeg": /\.jpe?g$/i, "image/png": /\.png$/i,
          "image/webp": /\.webp$/i, "application/pdf": /\.pdf$/i }[format];
        return Boolean(extension?.test(file.name));
      }
      return format.endsWith("/*") ? file.type.toLowerCase().startsWith(format.slice(0, -1)) : file.type.toLowerCase() === format;
    }));
    if (invalid) return input.title || `${controlLabel(input)} — select a supported file type.`;
  }
  const password = form.querySelector<HTMLInputElement>('input[type="password"][autocomplete="new-password"]');
  if (password && !password.value.trim()) return "Enter a password that includes a non-space character.";
  if (password && data.has("confirm_password") && password.value !== data.get("confirm_password")) {
    form.querySelector<HTMLInputElement>("[name=confirm_password]")?.focus();
    return "The passwords must match.";
  }
  const schedule = form.querySelector<HTMLElement>("[data-schedule-error]");
  if (schedule?.dataset.scheduleError) {
    schedule.focus();
    return schedule.dataset.scheduleError;
  }
  if (submitter?.getAttribute("data-requires-reason") === "true" && !String(data.get("reason") ?? "").trim()) {
    form.querySelector<HTMLElement>("[name=reason]")?.focus();
    return "Enter a reason for rejecting this submission.";
  }
}
