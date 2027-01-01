"""Populate a freshly migrated development database with the ChargeLink showcase."""

import argparse
import secrets
from base64 import b64encode
from datetime import datetime, time, timedelta
from os import getenv
from pathlib import Path
from uuid import UUID
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw, ImageFont
from psycopg import sql
from psycopg.types.json import Jsonb

from app.auth import password_hash
from app.database import Connection, connect
from app.evidence import EvidenceCheck, SampleProof, required_ai_documents
from app.gallery import normalize_photo
from app.seed import SEED_LOCK, SHOWCASE_ADMIN_ID, demo_id

IST = ZoneInfo("Asia/Kolkata")

DRIVERS = (
    ("anaya", "Anaya Kulkarni", "Tata", "Nexon EV", 45, 60),
    ("neel", "Neel Shah", "Mahindra", "XUV400", 39.4, 50),
    ("ira", "Ira Deshmukh", "MG", "ZS EV", 50.3, 50),
    ("vivaan", "Vivaan Mehta", "Hyundai", "Kona Electric", 39.2, 50),
    ("tara", "Tara Joshi", "BYD", "Atto 3", 60.5, 80),
)
OPERATORS = (
    ("indigo", "Aarav Bendre", "Indigo Current Mobility", "demo_wallet"),
    ("harbour", "Mira Rane", "Harbour Loop Charging", "demo_bank"),
    ("monsoon", "Kabir Ranade", "Monsoon Grid Services", "demo_wallet"),
)
# Approximate neighbourhood centres for fictional sites, with no street-level addresses.
STATIONS = (
    ("kothrud", "Kothrud", "Pune", 18.5080, 73.8077, 0),
    ("hinjawadi", "Hinjawadi", "Pune", 18.5914, 73.7389, 0),
    ("hadapsar", "Hadapsar", "Pune", 18.5024, 73.9270, 0),
    ("aundh", "Aundh", "Pune", 18.5575, 73.8079, 0),
    ("shivajinagar", "Shivajinagar", "Pune", 18.5303, 73.8474, 0),
    ("bandra", "Bandra West", "Mumbai", 19.0553, 72.8264, 1),
    ("andheri", "Andheri East", "Mumbai", 19.1165, 72.8552, 1),
    ("powai", "Powai", "Mumbai", 19.1227, 72.9055, 1),
    ("bkc", "Bandra Kurla Complex", "Mumbai", 19.0679, 72.8653, 1),
    ("borivali", "Borivali West", "Mumbai", 19.2290, 72.8447, 1),
    ("baner", "Baner", "Pune", 18.5647, 73.7763, 2),
    ("viman-nagar", "Viman Nagar", "Pune", 18.5671, 73.9143, 2),
    ("wakad", "Wakad", "Pune", 18.5997, 73.7630, 2),
    ("chembur", "Chembur", "Mumbai", 19.0639, 72.8996, 2),
    ("lower-parel", "Lower Parel", "Mumbai", 18.9943, 72.8299, 2),
)
FUTURE_OPERATORS = (
    ("copper", "Leena Kale", "Copper Mile Charging"),
    ("cedar", "Nikhil Vartak", "Cedar Volt Mobility"),
)


def sid(label: str) -> UUID:
    return demo_id(f"showcase:{label}")


def add(db: Connection, table: str, **columns) -> None:
    statement = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
        sql.Identifier(table),
        sql.SQL(", ").join(map(sql.Identifier, columns)),
        sql.SQL(", ").join(sql.Placeholder() for _ in columns),
    )
    db.execute(statement, tuple(columns.values()))


def write_credentials(data_dir: Path, accounts: list[dict]) -> None:
    lines = ["# ChargeLink demo accounts", "",
             "These credentials belong to fictional accounts in the local demo database.", "",
             "| Role | Name | Company | Email | Password |", "| --- | --- | --- | --- | --- |"]
    for entry in accounts:
        lines.append(f"| {entry['role'].title()} | {entry['display_name']} | {entry['company'] or '—'} | "
                     f"`{entry['email']}` | `{entry['password']}` |")
    path = data_dir / "Demo Accounts.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    path.chmod(0o600)


def account_rows() -> list[dict]:
    users = [(slug, name, "driver", "") for slug, name, *_ in DRIVERS]
    users.extend((slug, name, "operator", company) for slug, name, company, _ in OPERATORS)
    users.append(("admin", "ChargeLink Demo Administrator", "admin", ""))
    return [
        dict(id=sid(slug), role=role, display_name=name, company=company,
             email=f"{slug}.{role}@demo.chargelink.test", password=secrets.token_urlsafe(15))
        for slug, name, role, company in users
    ]


def sample_documents(data_dir: Path) -> None:
    groups = {
        "operator-documents": [(slug, name, company) for slug, name, company, _ in OPERATORS],
        "future-operator-documents": FUTURE_OPERATORS,
    }
    number = 101
    for directory, companies in groups.items():
        folder = data_dir / directory
        folder.mkdir(parents=True, exist_ok=True)
        for slug, person, company in companies:
            for kind, heading, fields in (
                ("business_registration", "Business Registration Certificate",
                 [f"Registered entity: {company}", f"Business name: {company}",
                  f"CIN: U93090MH2099PTC{number:06}", f"Authorized representative: {person}", "Expiry: 2099-12-31"]),
                ("signatory_id", "Authorized Signatory Identification",
                 [f"Name of holder: {person}", f"PAN: ZZQPX{number:04}Z",
                  "Role: Authorized signatory", "Expiry: 2099-11-30"]),
            ):
                image = Image.new("RGB", (1460, 850), "#f9fcfb")
                draw = ImageDraw.Draw(image)
                draw.rectangle((0, 0, 1460, 122), fill="#143d39")
                draw.text((78, 39), "CHARGELINK  /  SAMPLE DOCUMENT", fill="white", font=ImageFont.load_default(size=35))
                draw.text((78, 179), heading, fill="#17342f", font=ImageFont.load_default(size=48))
                for index, field in enumerate(fields):
                    draw.text((78, 290 + index * 72), field, fill="#142921", font=ImageFont.load_default(size=36))
                draw.line((78, 724, 1382, 724), fill="#7ba893", width=3)
                draw.text((78, 757), "FICTIONAL SAMPLE. ONLY FOR CHARGELINK TESTING.",
                          fill="#30574e", font=ImageFont.load_default(size=31))
                image.save(folder / f"{slug}-{kind}.jpg", quality=92, optimize=True)
            number += 1


def load_photos(data_dir: Path) -> dict[str, bytes]:
    photos = {}
    for slug, *_ in STATIONS:
        file = data_dir / "station-photos" / f"{slug}.jpg"
        photos[slug] = normalize_photo(SampleProof(filename=file.name, base64=b64encode(file.read_bytes()).decode("ascii")))
    if len(set(photos.values())) != len(STATIONS):
        raise ValueError("Every station needs its own photo.")
    return photos


def add_accounts(db: Connection, data_dir: Path, accounts: list[dict], created: datetime) -> None:
    for entry in accounts:
        add(db, "accounts", id=entry["id"], role=entry["role"], display_name=entry["display_name"],
            email=entry["email"], password_hash=password_hash.hash(entry["password"]), demo_only=True, created_at=created)
    for index, (slug, _, make, model, battery, max_dc) in enumerate(DRIVERS, 1):
        add(db, "vehicles", id=sid(f"{slug}:vehicle"), driver_id=sid(slug), make=make, model=model,
            registration_number=f"CL-SAMPLE-{index:03}", battery_kwh=battery, connector_type="CCS2",
            max_ac_kw=7.2, max_dc_kw=max_dc, is_default=True, created_at=created)
    for slug, contact, company, destination in OPERATORS:
        add(db, "operator_profiles", account_id=sid(slug), name=company, operator_type="authorized",
            payout_destination=destination, created_at=created)
        for kind in required_ai_documents("authorized"):
            filename = f"{slug}-{kind}.jpg"
            document_id = sid(f"{slug}:document:{kind}")
            add(db, "operator_documents", id=document_id, operator_id=sid(slug), document_type=kind, filename=filename,
                content=(data_dir / "operator-documents" / filename).read_bytes(), is_current=True, ai_consent=True, created_at=created)
            add(db, "operator_ai_reviews", id=sid(f"{slug}:document-review:{kind}"), document_id=document_id,
                subject_name=company if kind == "business_registration" else contact, status="pass",
                model="local-showcase-fixture", findings=Jsonb(["Name and document type match the sample profile."]),
                created_at=created, completed_at=created)


def add_verification(db: Connection, target: str, revision: UUID, operator: tuple, address: str,
                     when: datetime, *, manual: bool = False) -> None:
    slug, contact, company, _ = operator
    verification_id = sid(f"{revision}:verification")
    required = required_ai_documents("authorized")
    checks = [
        EvidenceCheck(document_id=sid(f"{slug}:document:{kind}"), document_type=kind, source="profile",
                      outcome="pass", confidence=None, risk="low", explanation="Sample credentials match the operator profile.")
        .model_dump(mode="json")
        for kind in required
    ]
    outcome = "manual" if manual else "pass"
    reason = "Confirm the proposed access arrangements with the operator." if manual else "Sample listing checks passed."
    add(db, "listing_verifications", id=verification_id, **{f"{target}_revision_id": revision},
        outcome=outcome, risk="medium" if manual else "low", findings=Jsonb([reason]), checks=Jsonb(checks),
        rules_snapshot=Jsonb({"verification_mode": "operator_ai", "required_documents": list(required),
                             "operator_explanation_detail": "detailed", "auto_decisions": True}),
        model_version="local-showcase-fixture", submitted_business_name=company,
        submitted_contact_name=contact, submitted_station_address=address, created_at=when, completed_at=when)
    for kind in required:
        add(db, "verification_operator_documents", verification_id=verification_id, document_id=sid(f"{slug}:document:{kind}"))
        add(db, "verification_operator_ai_reviews", verification_id=verification_id, review_id=sid(f"{slug}:document-review:{kind}"))
    if not manual:
        add(db, "approval_decisions", id=sid(f"{revision}:approval"), **{f"{target}_revision_id": revision},
            actor_type="admin", admin_id=SHOWCASE_ADMIN_ID, decision="approved",
            reason="Approved for the local showcase.", created_at=when)
    add(db, "audit_log", id=sid(f"{revision}:audit"), actor_id=SHOWCASE_ADMIN_ID, actor_type="user",
        action="listing_review_started" if manual else "listing_approved", target_id=revision, reason=reason, created_at=when)


def add_listings(db: Connection, photos: dict[str, bytes], created: datetime, now: datetime) -> None:
    for index, (slug, area, city, latitude, longitude, operator_no) in enumerate(STATIONS):
        operator = OPERATORS[operator_no]
        station = sid(f"{slug}:station")
        public_area = f"{area}, {city}"
        name = f"{area} {('Charging Hub', 'EV Plaza', 'Charge Point')[index % 3]}"
        fields = dict(station_id=station, name=name, station_type="authorized", address=public_area,
                      public_area=public_area, latitude=latitude, longitude=longitude,
                      facilities=Jsonb(["Parking", "Waiting area", ("Washroom", "Café", "Wi-Fi")[index % 3]]))
        add(db, "stations", id=station, operator_id=sid(operator[0]), created_at=created)
        station_revision = sid(f"{slug}:station-revision")
        add(db, "station_revisions", id=station_revision, **fields, approval_status="approved",
            is_published=True, created_at=created)
        add(db, "station_gallery_photos", id=sid(f"{slug}:photo"), station_revision_id=station_revision,
            slot=1, filename=f"{slug}.jpg", content=photos[slug])
        add_verification(db, "station", station_revision, operator, public_area, created)
        if index % 5 == 0:
            proposed = sid(f"{slug}:proposed")
            add(db, "station_revisions", id=proposed, **{**fields, "facilities": Jsonb(["Parking", "Waiting area", "24/7 security"])},
                approval_status="under_review", is_published=False, created_at=now - timedelta(hours=2))
            add(db, "station_gallery_photos", id=sid(f"{slug}:proposed-photo"), station_revision_id=proposed,
                slot=1, filename=f"{slug}.jpg", content=photos[slug])
            add_verification(db, "station", proposed, operator, public_area, now - timedelta(hours=2), manual=True)
        schedule = [dict(weekday=day, opens_at="07:00:00", closes_at="22:00:00") for day in range(7)]
        for kind, connector, power, rate in (
            ("DC", "CCS2", (30, 50, 60)[index % 3], 40000 + (index % 5) * 2500),
            ("AC", "Type 2", (7.2, 11, 22)[index % 3], 14000 + (index % 5) * 1000),
        ):
            charger = sid(f"{slug}:{kind}")
            revision = sid(f"{slug}:{kind}:revision")
            add(db, "chargers", id=charger, station_id=station, created_at=created)
            add(db, "charger_revisions", id=revision, charger_id=charger, charger_type=kind, connector_type=connector,
                power_kw=power, price_per_hour_paise=rate, approval_status="approved", is_published=True,
                proposed_schedule=Jsonb(schedule), created_at=created)
            for day in range(7):
                add(db, "charger_operating_hours", id=sid(f"{charger}:hours:{day}"), charger_id=charger,
                    weekday=day, opens_at=time(7), closes_at=time(22))
            add_verification(db, "charger", revision, operator, public_area, created)


def add_payment(db: Connection, booking: UUID, amount: int, captured: bool, created: datetime) -> UUID:
    payment = sid(f"{booking}:payment")
    add(db, "gateway_orders", booking_id=booking, provider="local_test", provider_order_id=f"local_order_{booking.hex}",
        amount_paise=amount, created_at=created)
    add(db, "gateway_payments", id=payment, booking_id=booking, provider="local_test",
        provider_reference=f"local_pay_{payment.hex}", status="captured" if captured else "failed",
        amount_paise=amount, accepted=captured, created_at=created, captured_at=created if captured else None)
    add(db, "payment_attempts", id=sid(f"{booking}:attempt"), booking_id=booking, request_id=sid(f"{booking}:payment-request"),
        gateway_payment_id=payment, status="captured" if captured else "declined", amount_paise=amount, created_at=created)
    return payment


def add_booking(db: Connection, driver: tuple, index: int, station_index: int, start: datetime, state: str,
                scenario: str, paid_at: datetime) -> UUID:
    driver_slug, _, make, model, battery, max_dc = driver
    slug, area, city, latitude, longitude, operator_no = STATIONS[station_index]
    booking = sid(f"{driver_slug}:booking:{scenario}")
    slot = sid(f"{booking}:slot")
    charger = sid(f"{slug}:DC")
    station = sid(f"{slug}:station")
    operator = sid(OPERATORS[operator_no][0])
    price = 40000 + (station_index % 5) * 2500
    confirmed = state != "expired"
    settled = start + timedelta(hours=6)
    reason = "The site closed early due to scheduled electrical maintenance."
    snapshot = dict(station_name=f"{area} {('Charging Hub', 'EV Plaza', 'Charge Point')[station_index % 3]}",
                    station_type="authorized", public_location=f"{area}, {city}", address=f"{area}, {city}",
                    latitude=latitude, longitude=longitude, charger_type="DC", connector_type="CCS2",
                    power_kw=(30, 50, 60)[station_index % 3], vehicle=f"{make} {model}",
                    vehicle_registration=f"CL-SAMPLE-{index + 1:03}", vehicle_battery_kwh=battery,
                    vehicle_max_ac_kw=7.2, vehicle_max_dc_kw=max_dc)
    add(db, "booking_slots", id=slot, charger_id=charger, starts_at=start)
    add(db, "bookings", id=booking, slot_id=slot, driver_id=sid(driver_slug), vehicle_id=sid(f"{driver_slug}:vehicle"),
        request_id=sid(f"{booking}:request"), status=state, amount_paise=price, commission_paise=price // 10,
        hold_expires_at=paid_at + timedelta(minutes=12), confirmed_at=paid_at if confirmed else None,
        release_eligible_at=settled, settled_at=settled if state == "completed" else None,
        cancelled_at=start - timedelta(hours=1) if state == "cancelled" else None,
        cancellation_reason=reason if state == "cancelled" else None, snapshot=Jsonb(snapshot),
        created_at=paid_at - timedelta(minutes=3))
    payment = add_payment(db, booking, price, confirmed, paid_at)
    if state == "completed":
        reviews = ("The bay was easy to find and the connector worked on the first try.",
                   "Clean charging bays with clear access and space to wait.",
                   "Charging started on time. The site was easy to reach.")
        add(db, "station_reviews", booking_id=booking, station_id=station, driver_id=sid(driver_slug),
            rating=4 + index % 2, content=reviews[station_index % len(reviews)], created_at=start + timedelta(hours=1, minutes=10))
    if state == "cancelled":
        refund = sid(f"{booking}:refund")
        processed = start - timedelta(hours=1)
        add(db, "gateway_refunds", id=refund, payment_id=payment, amount_paise=price, reason=reason, kind="booking",
            status="processed", provider_reference=f"local_refund_{refund.hex}", created_at=processed, processed_at=processed)
        add(db, "booking_refunds", booking_id=booking, amount_paise=price, reason=reason, status="processed",
            gateway_refund_id=refund, created_at=processed, processed_at=processed)
        add(db, "audit_log", id=sid(f"{booking}:cancelled"), actor_type="user", actor_id=operator,
            action="booking_cancelled", target_id=booking, reason=reason, created_at=processed)
    return booking


def add_activity(db: Connection, now: datetime) -> None:
    morning = now.replace(hour=11, minute=0, second=0, microsecond=0)
    for index, driver in enumerate(DRIVERS):
        slug = driver[0]
        for operator_no in range(3):
            station_index = 5 * operator_no + index
            start = morning - timedelta(days=7 - operator_no)
            add_booking(db, driver, index, station_index, start, "completed", f"visit-{operator_no}",
                        start - timedelta(hours=20))
            station = sid(f"{STATIONS[station_index][0]}:station")
            add(db, "station_favorites", driver_id=sid(slug), station_id=station, created_at=start)
        first = 5 * (index % 3) + index
        cancelled = morning - timedelta(days=3)
        add_booking(db, driver, index, first, cancelled, "cancelled", "refund", cancelled - timedelta(days=1))
        upcoming = morning + timedelta(days=2 + index % 2)
        upcoming_id = add_booking(db, driver, index, first, upcoming, "confirmed", "upcoming", now - timedelta(minutes=20))
        expired = morning - timedelta(days=1)
        add_booking(db, driver, index, first, expired, "expired", "declined", expired - timedelta(hours=4))
        incident = morning - timedelta(days=2, hours=1)
        complaint_booking = add_booking(db, driver, index, first, incident, "confirmed", "complaint", incident - timedelta(days=1))
        complaint = sid(f"{slug}:complaint")
        opened = incident + timedelta(hours=1, minutes=5)
        issue = "The charging bay was blocked during my reserved time." if index % 2 else "The charger stopped during my session."
        add(db, "complaints", id=complaint, booking_id=complaint_booking, category="charger_fault" if index % 2 == 0 else "other",
            description=issue, status="raised", assigned_to="admin" if index % 2 else "operator", created_at=opened)
        add(db, "complaint_events", id=sid(f"{complaint}:raised"), complaint_id=complaint, actor_id=sid(slug),
            action="raised", created_at=opened)
        add(db, "notifications", id=sid(f"{slug}:notice"), recipient_id=sid(slug), event_key=f"booking:{upcoming_id}",
            message="Your charging session is confirmed.", link=f"/driver/bookings/{upcoming_id}", created_at=now)
    for slug, _, _, destination in OPERATORS:
        operator = sid(slug)
        for status, amount, offset in (("paid", 20000, 4), ("requested", 15000, 0)):
            withdrawal = sid(f"{slug}:withdrawal:{status}")
            requested = now - timedelta(days=offset, hours=2)
            add(db, "withdrawals", id=withdrawal, operator_id=operator, amount_paise=amount,
                balance_at_request_paise=160000 if status == "paid" else 170000, status=status,
                decided_by=SHOWCASE_ADMIN_ID if status == "paid" else None,
                decided_at=requested + timedelta(hours=1) if status == "paid" else None,
                payout_destination=destination, payout_provider="local_test" if status == "paid" else None,
                payout_status="processed" if status == "paid" else None,
                payout_reference=f"DEMO-{withdrawal.hex}" if status == "paid" else None, created_at=requested)
        add(db, "notifications", id=sid(f"{slug}:notice"), recipient_id=operator, event_key=f"showcase:{slug}:review",
            message="A station update is in the review queue.", link="/operator", created_at=now - timedelta(hours=2))
    add(db, "notifications", id=sid("admin:notice"), recipient_id=SHOWCASE_ADMIN_ID, event_key="showcase:admin:queue",
        message="Station updates are ready for review.", link="/admin/reviews", created_at=now - timedelta(hours=2))


def seed_showcase(data_dir: Path, target: str) -> None:
    if getenv("APP_ENV") != "development":
        raise SystemExit("The showcase requires APP_ENV=development.")
    with connect() as db:
        if db.info.dbname != target:
            raise SystemExit(f"Expected to connect to database {target}.")
        db.execute("SELECT pg_advisory_xact_lock(%s)", (SEED_LOCK,))
        if db.execute("SELECT 1 FROM accounts WHERE id = %s", (SHOWCASE_ADMIN_ID,)).fetchone():
            print("The showcase is already installed.")
            return
        for table in ("accounts", "stations", "chargers", "bookings", "audit_log"):
            if db.execute(sql.SQL("SELECT 1 FROM {} LIMIT 1").format(sql.Identifier(table))).fetchone():
                raise SystemExit("The target contains existing data. Use a freshly migrated database.")
        data_dir.mkdir(parents=True, exist_ok=True)
        photos = load_photos(data_dir)
        sample_documents(data_dir)
        accounts = account_rows()
        now = datetime.now(IST).replace(microsecond=0)
        created = now - timedelta(days=12)
        add_accounts(db, data_dir, accounts, created)
        add_listings(db, photos, created, now)
        add_activity(db, now)
        write_credentials(data_dir, accounts)
    print("Seeded 5 drivers, 3 operators, 1 administrator, 15 stations, 30 chargers and 35 bookings.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, required=True, help="Path containing station-photos and receiving the credential files")
    parser.add_argument("--database", required=True, help="Name of the freshly migrated target database")
    args = parser.parse_args()
    seed_showcase(args.assets, args.database)
