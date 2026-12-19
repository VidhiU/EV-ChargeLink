"use client";

import type { Vehicle } from "@/lib/contracts";

export function DiscoveryVehicleSelect({ vehicles, selectedId }: { vehicles: Vehicle[]; selectedId: string }) {
  return <select className="field" id="discovery-vehicle" name="vehicle" key={selectedId} defaultValue={selectedId}
    onChange={(event) => {
      const form = event.currentTarget.form;
      const compatible = form?.elements.namedItem("compatible");
      if (compatible instanceof HTMLSelectElement) compatible.value = "true";
      form?.requestSubmit();
    }}>
    {vehicles.map((vehicle) => <option key={vehicle.id} value={vehicle.id}>{vehicle.make} {vehicle.model} · {vehicle.connector_type}</option>)}
  </select>;
}
