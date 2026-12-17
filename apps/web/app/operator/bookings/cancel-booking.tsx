import { operatorTool } from "@/app/operations-actions";
import { WorkflowForm } from "@/app/workflow-form";

export function CancelBooking({ bookingId }: { bookingId: string }) {
  return <details className="edit-panel">
    <summary>Cancel booking</summary>
    <WorkflowForm action={operatorTool}>
      <input type="hidden" name="id" value={bookingId} />
      <input type="hidden" name="action" value="cancel-booking" />
      <label className="field-label">Category<select className="field" name="category">
        <option value="charger_fault">Charger fault</option>
        <option value="operator_unavailable">Operator unavailable</option>
        <option value="other">Other</option>
      </select></label>
      <label className="field-label">Reason<input className="field" name="reason" maxLength={600} required /></label>
      <button className="outline-button danger-button">Cancel and issue test refund</button>
    </WorkflowForm>
  </details>;
}
