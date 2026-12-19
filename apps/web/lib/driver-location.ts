import { cookies } from "next/headers";

export const driverLocationCookie = "chargelink_driver_location";
export type Position = { latitude: number; longitude: number };

export function validPosition(value: Position): boolean {
  return Number.isFinite(value.latitude) && Math.abs(value.latitude) <= 90 &&
    Number.isFinite(value.longitude) && Math.abs(value.longitude) <= 180;
}

export async function readDriverLocation(accountId: string): Promise<Position | null> {
  try {
    const value = JSON.parse((await cookies()).get(driverLocationCookie)?.value ?? "null");
    if (value?.accountId === accountId && validPosition(value)) {
      return { latitude: value.latitude, longitude: value.longitude };
    }
  } catch {
    // Treat an invalid or obsolete location cookie as location disabled.
  }
  return null;
}
