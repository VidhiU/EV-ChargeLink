from datetime import time
from decimal import Decimal
from os import getenv
from uuid import UUID, uuid5

from psycopg.types.json import Jsonb

from app.auth import password_hash
from app.database import connect

DEMO_NAMESPACE = UUID("7987164f-094b-4bf0-b0b9-805ad5f81ea1")
DEMO_DRIVER_PHONE = "+919000000001"
DEMO_DRIVER_EMAIL = "driver@chargelink.test"
DEMO_DRIVER_PASSWORD = "driver-demo-only"
SEED_LOCK = 528330002


def demo_id(name: str) -> UUID:
    return uuid5(DEMO_NAMESPACE, name)


SHOWCASE_ADMIN_ID = demo_id("showcase:admin")


def seed() -> None:
    if getenv("APP_ENV") != "development":
        raise SystemExit("Demo accounts can only be seeded with APP_ENV=development.")
    driver, operator, admin = (demo_id(role) for role in ("driver", "operator", "admin"))
    station, charger, station_revision, charger_revision = (
        demo_id(name) for name in ("station", "charger", "station_revision", "charger_revision")
    )
    driver_password_hash = password_hash.hash(DEMO_DRIVER_PASSWORD)
    with connect() as db, db.cursor() as cursor:
        db.execute("SELECT pg_advisory_xact_lock(%s)", (SEED_LOCK,))
        if db.execute("SELECT 1 FROM accounts WHERE id = %s", (SHOWCASE_ADMIN_ID,)).fetchone():
            print("Showcase database detected. Skipping the starter dataset.")
            return
        cursor.executemany("""
            INSERT INTO accounts (id, role, display_name, phone, email, password_hash, demo_only)
            VALUES (%s, %s, %s, %s, %s, %s, true) ON CONFLICT (id) DO NOTHING
        """, [
            (driver, "driver", "Aditi Shah", DEMO_DRIVER_PHONE, DEMO_DRIVER_EMAIL, driver_password_hash),
            (operator, "operator", "Rohan Patil", None, "operator@chargelink.test", password_hash.hash("operator-demo-only")),
            (admin, "admin", "ChargeLink Admin", None, "admin@chargelink.test", password_hash.hash("admin-demo-only")),
        ])
        cursor.execute("""
            UPDATE accounts SET email = %s, password_hash = %s
            WHERE id = %s AND role = 'driver' AND demo_only AND password_hash IS NULL
        """, (DEMO_DRIVER_EMAIL, driver_password_hash, driver))
        cursor.execute("""
            INSERT INTO operator_profiles (account_id, name, operator_type)
            VALUES (%s, 'Pune Charge Co.', 'authorized') ON CONFLICT (account_id) DO NOTHING
        """, (operator,))
        cursor.execute("""
            INSERT INTO vehicles (id, driver_id, make, model, registration_number, battery_kwh,
                                  connector_type, max_ac_kw, max_dc_kw, is_default)
            VALUES (%s, %s, 'Tata', 'Nexon EV', 'MH12-CL-0101', 40.50, 'CCS2', 7.20, 50.00, true)
            ON CONFLICT (id) DO NOTHING
        """, (demo_id("vehicle"), driver))
        cursor.execute("INSERT INTO stations (id, operator_id) VALUES (%s, %s) ON CONFLICT (id) DO NOTHING",
                       (station, operator))
        cursor.execute("""
            INSERT INTO station_revisions (id, station_id, name, station_type, address, public_area,
                                           latitude, longitude, facilities, approval_status, is_published)
            VALUES (%s, %s, 'Kothrud Charging Hub', 'authorized', 'Mayur Colony, Kothrud, Pune',
                    'Kothrud, Pune', 18.505200, 73.815500, %s, 'approved', true)
            ON CONFLICT (id) DO NOTHING
        """, (station_revision, station, Jsonb(["Parking", "Waiting area"])))
        cursor.execute("INSERT INTO chargers (id, station_id) VALUES (%s, %s) ON CONFLICT (id) DO NOTHING",
                       (charger, station))
        cursor.execute("""
            INSERT INTO charger_revisions (id, charger_id, charger_type, connector_type, power_kw,
                                           price_per_hour_paise, approval_status, is_published)
            VALUES (%s, %s, 'DC', 'CCS2', 30.00, 45000, 'approved', true) ON CONFLICT (id) DO NOTHING
        """, (charger_revision, charger))
        cursor.executemany("""
            INSERT INTO charger_operating_hours (id, charger_id, weekday, opens_at, closes_at)
            SELECT %s, %s, %s, %s, %s FROM charger_revisions
            WHERE id = %s AND is_published ON CONFLICT DO NOTHING
        """, [(demo_id(f"hours-{day}"), charger, day, time(8), time(20), charger_revision) for day in range(7)])
        cursor.executemany("""
            INSERT INTO approval_decisions (id, station_revision_id, charger_revision_id, admin_id,
                                            actor_type, decision, reason)
            VALUES (%s, %s, %s, %s, 'admin', 'approved', %s) ON CONFLICT (id) DO NOTHING
        """, [
            (demo_id("approve-station"), station_revision, None, admin, "Demo station approved for local testing."),
            (demo_id("approve-charger"), None, charger_revision, admin, "Demo charger approved for local testing."),
        ])
    print("Demo accounts, station, and charger are ready.")


if __name__ == "__main__":
    seed()
