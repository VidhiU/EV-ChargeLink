import { titleCase } from "@/lib/booking-ui";
import { driverTool } from "@/app/operations-actions";
import { WorkflowForm } from "@/app/workflow-form";

export function ReportIssueForm({ bookingId }: { bookingId: string }) {
  return <WorkflowForm action={driverTool}>
    <input type="hidden" name="id" value={bookingId} />
    <input type="hidden" name="action" value="report" />
    <label className="field-label">Category<select className="field" name="category">
      {["charger_fault", "operator_unavailable", "other"].map((value) =>
        <option key={value} value={value}>{titleCase(value)}</option>)}
    </select></label>
    <label className="field-label">Describe the issue<textarea className="field" name="description" maxLength={600} required /></label>
    <label className="field-label">Photo (optional)<input className="field" type="file" name="photo" accept="image/*" /></label>
    <button className="green-button">Submit complaint</button>
  </WorkflowForm>;
}
