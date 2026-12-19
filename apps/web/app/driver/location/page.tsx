import Link from "next/link";
import { requireWorkspace } from "@/lib/api";
import { query } from "@/lib/booking-ui";
import { OnboardingShell } from "../onboarding-shell";
import { LocationButton } from "../station-map";

export default async function LocationPage({ searchParams }: { searchParams: Promise<{ vehicle?: string }> }) {
  const { account } = await requireWorkspace("driver");
  const { vehicle } = await searchParams;
  return <OnboardingShell account={account} step={3}>
    <h1>Location access</h1>
    <p className="muted">Find chargers near your approximate location or search for an area yourself. You can expand the search radius on the map.</p>
    <div className="inline-form location-actions">
      <LocationButton />
      <Link href={`/driver${query({ vehicle })}`} className="green-button">Find Stations →</Link>
    </div>
  </OnboardingShell>;
}
