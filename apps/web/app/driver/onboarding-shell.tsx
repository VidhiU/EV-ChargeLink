import Link from "next/link";
import type { Identity } from "@/lib/contracts";
import { WorkspaceHeader } from "@/app/workspace-header";

export function OnboardingShell({ account, step, children }: {
  account: Identity;
  step: 1 | 2 | 3;
  children: React.ReactNode;
}) {
  return (
    <>
      <WorkspaceHeader account={account} minimal />
      <main className="flow-page onboarding-width">
        <ol className="stepper" aria-label="Driver onboarding">
          {["Profile Details", "Vehicle Details", "Location Access"].map((name, index) => (
            <li key={name} aria-current={index + 1 === step ? "step" : undefined}>
              <span className="step-count">{index + 1 < step ? "✓" : index + 1}</span>{name}
            </li>
          ))}
        </ol>
        <section className="surface roomy">{children}</section>
        {step > 1 && <Link href={step === 2 ? "/driver/vehicles" : "/driver/vehicles/new"} className="breadcrumb back-link">← Back</Link>}
      </main>
    </>
  );
}
