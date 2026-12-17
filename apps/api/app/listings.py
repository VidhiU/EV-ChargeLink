from base64 import b64decode
from binascii import Error as InvalidBase64
from datetime import time
from decimal import Decimal
from typing import Annotated, Literal
from urllib.parse import quote
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field, StringConstraints, model_validator
from psycopg import sql
from psycopg.types.json import Jsonb

from app.auth import Admin, CurrentAccount, Driver, Operator, require_development
from app.database import Connection, Db, Row
from app.events import audit, notify, notify_admins
from app.schemas import VehicleSummary


router = APIRouter(tags=["listings"])
REVIEW_STATES = ("submitted", "resubmitted", "under_review")
CONNECTORS = Literal["CCS2", "Type 2", "CHAdeMO", "GB/T", "NACS"]
TARGET = Literal["station", "charger"]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
VehicleName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Power = Annotated[Decimal, Field(gt=0, max_digits=7, decimal_places=2)]


class VehicleInput(BaseModel):
    make: VehicleName
    model: VehicleName
    registration_number: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=32)]
    connector_type: CONNECTORS
    battery_kwh: Power
    max_ac_kw: Power | None = None
    max_dc_kw: Power | None = None
    is_default: bool = False


class DriverProfileInput(BaseModel):
    display_name: Name


class SampleProof(BaseModel):
    filename: Name
    base64: str = Field(min_length=1, max_length=2_796_204)


class StationInput(BaseModel):
    name: Name
    station_type: Literal["authorized", "private"]
    address: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    public_area: Name
    latitude: Decimal = Field(ge=-90, le=90, decimal_places=6)
    longitude: Decimal = Field(ge=-180, le=180, decimal_places=6)
    facilities: list[Name] = Field(default_factory=list, max_length=12)
    proof: SampleProof | None = None


class HoursInput(BaseModel):
    weekday: int = Field(ge=0, le=6)
    opens_at: time
    closes_at: time | None

    @model_validator(mode="after")
    def valid_times(self):
        if self.opens_at.tzinfo or (self.closes_at and self.closes_at.tzinfo):
            raise ValueError("Enter operating hours in local IST without a time zone offset.")
        end = self.closes_at or time.max
        start_hour = self.opens_at.hour + bool(self.opens_at.minute or self.opens_at.second or self.opens_at.microsecond)
        if self.opens_at >= end or start_hour + 1 > (24 if self.closes_at is None else end.hour):
            raise ValueError("Each interval must contain at least one full hour starting on the hour.")
        return self


class ChargerInput(BaseModel):
    charger_type: Literal["AC", "DC"]
    connector_type: CONNECTORS
    power_kw: Power
    price_per_hour_paise: int = Field(gt=0, le=100_000_000)
    schedule: list[HoursInput] = Field(min_length=1, max_length=28)
    proof: SampleProof | None = None

    @model_validator(mode="after")
    def disjoint_hours(self):
        intervals = sorted(self.schedule, key=lambda item: (item.weekday, item.opens_at))
        for previous, current in zip(intervals, intervals[1:]):
            if previous.weekday == current.weekday and (previous.closes_at or time.max) > current.opens_at:
                raise ValueError("Operating intervals on the same day must not overlap.")
        return self


class SetupInput(BaseModel):
    station: StationInput
    charger: ChargerInput


class SubmissionResult(BaseModel):
    id: UUID


class ProofSummary(BaseModel):
    id: UUID
    filename: str


class ReviewItem(BaseModel):
    id: UUID
    target: TARGET
    name: str
    operator_name: str
    status: str
    submitted_at: str
    details: dict[str, str]
    proof: ProofSummary | None
    verification_outcome: str | None = None
    confidence: int | None = None
    findings: list[str] = Field(default_factory=list)


class ReviewDecisionInput(BaseModel):
    action: Literal["approve", "reject", "start_review"]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""

    @model_validator(mode="after")
    def rejection_needs_reason(self):
        if self.action == "reject" and not self.reason:
            raise ValueError("Enter a reason for rejecting this submission.")
        return self


@router.patch("/driver/profile", status_code=204)
def update_driver_profile(payload: DriverProfileInput, driver: Driver, db: Db) -> None:
    db.execute("UPDATE accounts SET display_name = %s WHERE id = %s", (payload.display_name, driver["id"]))
    db.commit()


@router.post("/driver/vehicles", status_code=201)
def add_vehicle(payload: VehicleInput, driver: Driver, db: Db) -> VehicleSummary:
    driver_id = driver["id"]
    db.execute("SELECT id FROM accounts WHERE id = %s FOR UPDATE", (driver_id,))
    has_vehicle = db.execute("""
        SELECT 1 FROM vehicles WHERE driver_id = %s AND archived_at IS NULL LIMIT 1
    """, (driver_id,)).fetchone()
    make_default = payload.is_default or not has_vehicle
    if make_default:
        db.execute("UPDATE vehicles SET is_default = false WHERE driver_id = %s AND archived_at IS NULL AND is_default",
                   (driver_id,))
    vehicle = db.execute("""
        INSERT INTO vehicles (id, driver_id, make, model, registration_number, battery_kwh,
                              connector_type, max_ac_kw, max_dc_kw, is_default)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING *
    """, (uuid4(), driver_id, payload.make, payload.model, payload.registration_number.upper(),
          payload.battery_kwh, payload.connector_type, payload.max_ac_kw, payload.max_dc_kw, make_default)).fetchone()
    db.commit()
    return VehicleSummary.model_validate(vehicle)


def owned_station(db: Connection, operator_id: UUID, station_id: UUID, *, lock: bool = False) -> Row:
    query = "SELECT * FROM stations WHERE id = %s AND operator_id = %s AND archived_at IS NULL"
    station = db.execute(query + (" FOR UPDATE" if lock else ""), (station_id, operator_id)).fetchone()
    if station is None:
        raise HTTPException(404, "Station not found.")
    return station


def decode_proof(proof: SampleProof) -> bytes:
    try:
        content = b64decode(proof.base64, validate=True)
    except InvalidBase64 as exc:
        raise HTTPException(422, "The sample file is invalid.") from exc
    if not 0 < len(content) <= 2 * 1024 * 1024:
        raise HTTPException(422, "Sample files must be between 1 byte and 2 MB.")
    return content


def save_proof(db: Connection, proof: SampleProof | None, target: TARGET, revision_id: UUID) -> None:
    if proof is None:
        return
    require_development()
    content = decode_proof(proof)
    db.execute("""
        INSERT INTO submission_proofs (id, station_revision_id, charger_revision_id, filename, content)
        VALUES (%s, %s, %s, %s, %s)
    """, (uuid4(), revision_id if target == "station" else None, revision_id if target == "charger" else None,
          proof.filename, content))


def revision_tables(target: TARGET):
    if target == "station":
        return tuple(map(sql.Identifier, ("stations", "station_revisions", "station_id")))
    return tuple(map(sql.Identifier, ("chargers", "charger_revisions", "charger_id")))


def next_submission_state(db: Connection, target: TARGET, parent_id: UUID) -> str:
    _, revisions, parent_column = revision_tables(target)
    revision_fk = sql.Identifier(f"{target}_revision_id")
    if db.execute(sql.SQL("""
        SELECT 1 FROM listing_appeals a JOIN approval_decisions d ON d.id = a.decision_id
        JOIN {} r ON r.id = d.{} WHERE r.{} = %s AND a.status = 'requested'
    """).format(revisions, revision_fk, parent_column), (parent_id,)).fetchone():
        raise HTTPException(409, "Wait for the appeal decision before resubmitting.")
    last = db.execute(sql.SQL("""
        SELECT approval_status FROM {} WHERE {} = %s ORDER BY created_at DESC, id DESC LIMIT 1
    """).format(revisions, parent_column), (parent_id,)).fetchone()
    if last and last["approval_status"] in REVIEW_STATES:
        raise HTTPException(409, "A submission for this listing is already in review.")
    return "resubmitted" if last and last["approval_status"] == "rejected" else "submitted"


def submit_station_revision(db: Connection, station_id: UUID, payload: StationInput, state: str) -> None:
    revision = uuid4()
    db.execute("""
        INSERT INTO station_revisions (id, station_id, name, station_type, address, public_area,
                                       latitude, longitude, facilities, approval_status)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    """, (revision, station_id, payload.name, payload.station_type, payload.address, payload.public_area,
          payload.latitude, payload.longitude, Jsonb(payload.facilities), state))
    save_proof(db, payload.proof, "station", revision)
    db.execute("INSERT INTO listing_verifications (id, station_revision_id) VALUES (%s,%s)", (uuid4(), revision))


def submit_charger_revision(db: Connection, charger_id: UUID, payload: ChargerInput, state: str) -> None:
    revision = uuid4()
    db.execute("""
        INSERT INTO charger_revisions (id, charger_id, charger_type, connector_type, power_kw,
                                       price_per_hour_paise, proposed_schedule, approval_status)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
    """, (revision, charger_id, payload.charger_type, payload.connector_type, payload.power_kw,
          payload.price_per_hour_paise, Jsonb([row.model_dump(mode="json") for row in payload.schedule]), state))
    save_proof(db, payload.proof, "charger", revision)
    db.execute("INSERT INTO listing_verifications (id, charger_revision_id) VALUES (%s,%s)", (uuid4(), revision))


@router.post("/operator/stations", status_code=201)
def create_station(payload: SetupInput, operator: Operator, db: Db) -> SubmissionResult:
    if not db.execute("SELECT 1 FROM operator_profiles WHERE account_id = %s", (operator["id"],)).fetchone():
        raise HTTPException(409, "This operator has no business profile.")
    station, charger = uuid4(), uuid4()
    db.execute("INSERT INTO stations (id, operator_id) VALUES (%s, %s)", (station, operator["id"]))
    submit_station_revision(db, station, payload.station, "submitted")
    db.execute("INSERT INTO chargers (id, station_id) VALUES (%s, %s)", (charger, station))
    submit_charger_revision(db, charger, payload.charger, "submitted")
    notify_admins(db, f"listing:new:{station}", "A new station and charger need review.", "/admin/reviews")
    db.commit()
    return SubmissionResult(id=station)


@router.post("/operator/stations/{station_id}/revisions", status_code=201)
def revise_station(station_id: UUID, payload: StationInput, operator: Operator, db: Db) -> SubmissionResult:
    owned_station(db, operator["id"], station_id, lock=True)
    submit_station_revision(db, station_id, payload, next_submission_state(db, "station", station_id))
    notify_admins(db, f"listing:station:{uuid4()}", "A station revision needs review.", "/admin/reviews")
    db.commit()
    return SubmissionResult(id=station_id)


@router.post("/operator/stations/{station_id}/chargers", status_code=201)
def add_charger(station_id: UUID, payload: ChargerInput, operator: Operator, db: Db) -> SubmissionResult:
    owned_station(db, operator["id"], station_id, lock=True)
    charger = uuid4()
    db.execute("INSERT INTO chargers (id, station_id) VALUES (%s, %s)", (charger, station_id))
    submit_charger_revision(db, charger, payload, "submitted")
    notify_admins(db, f"listing:new:{charger}", "A new charger needs review.", "/admin/reviews")
    db.commit()
    return SubmissionResult(id=charger)


@router.post("/operator/stations/{station_id}/chargers/{charger_id}/revisions", status_code=201)
def revise_charger(station_id: UUID, charger_id: UUID, payload: ChargerInput, operator: Operator, db: Db) -> SubmissionResult:
    owned_station(db, operator["id"], station_id)
    if not db.execute("""
        SELECT id FROM chargers WHERE id = %s AND station_id = %s AND archived_at IS NULL FOR UPDATE
    """, (charger_id, station_id)).fetchone():
        raise HTTPException(404, "Charger not found.")
    submit_charger_revision(db, charger_id, payload, next_submission_state(db, "charger", charger_id))
    notify_admins(db, f"listing:charger:{uuid4()}", "A charger revision needs review.", "/admin/reviews")
    db.commit()
    return SubmissionResult(id=charger_id)


@router.get("/admin/reviews")
def review_queue(_: Admin, db: Db) -> list[ReviewItem]:
    rows = db.execute("""
        SELECT r.id, 'station' AS target, r.name, o.name AS operator_name, r.approval_status AS status,
               r.created_at, jsonb_build_object('Type', r.station_type, 'Address', r.address,
                     'Coordinates', concat(r.latitude, ', ', r.longitude)) AS details,
               p.id AS proof_id, p.filename, v.outcome AS verification_outcome, v.confidence,
               coalesce(v.findings, '[]'::jsonb) AS findings
        FROM station_revisions r JOIN stations s ON s.id = r.station_id
        JOIN operator_profiles o ON o.account_id = s.operator_id
        LEFT JOIN submission_proofs p ON p.station_revision_id = r.id
        LEFT JOIN listing_verifications v ON v.station_revision_id = r.id
        WHERE s.archived_at IS NULL AND r.approval_status = ANY(%s) AND v.outcome IS DISTINCT FROM 'pending'
        UNION ALL
        SELECT r.id, 'charger', concat(sr.name, ' — ', r.connector_type, ' charger'), o.name,
               r.approval_status, r.created_at,
               jsonb_build_object('Connector', r.connector_type, 'Charger', concat(r.charger_type, ' · ', r.power_kw, ' kW'),
                                  'Hourly rate', concat('₹', to_char(r.price_per_hour_paise / 100.0, 'FM999999990.00'))),
               p.id, p.filename, v.outcome, v.confidence, coalesce(v.findings, '[]'::jsonb)
        FROM charger_revisions r JOIN chargers c ON c.id = r.charger_id
        JOIN stations s ON s.id = c.station_id JOIN operator_profiles o ON o.account_id = s.operator_id
        JOIN LATERAL (SELECT name FROM station_revisions WHERE station_id = s.id ORDER BY created_at DESC, id DESC LIMIT 1) sr ON true
        LEFT JOIN submission_proofs p ON p.charger_revision_id = r.id
        LEFT JOIN listing_verifications v ON v.charger_revision_id = r.id
        WHERE s.archived_at IS NULL AND c.archived_at IS NULL AND r.approval_status = ANY(%s)
          AND v.outcome IS DISTINCT FROM 'pending'
        ORDER BY created_at, id
    """, (list(REVIEW_STATES), list(REVIEW_STATES)))
    return [
        ReviewItem(**row, submitted_at=row["created_at"].isoformat(),
                   proof=ProofSummary(id=row["proof_id"], filename=row["filename"]) if row["proof_id"] else None)
        for row in rows
    ]


@router.get("/listing-proofs/{proof_id}", response_class=Response)
def download_proof(proof_id: UUID, account: CurrentAccount, db: Db) -> Response:
    proof = db.execute("""
        SELECT p.content, p.filename FROM submission_proofs p
        LEFT JOIN station_revisions sr ON sr.id = p.station_revision_id
        LEFT JOIN charger_revisions cr ON cr.id = p.charger_revision_id
        LEFT JOIN chargers c ON c.id = cr.charger_id
        JOIN stations s ON s.id = coalesce(sr.station_id, c.station_id)
        WHERE p.id = %s AND (%s = 'admin' OR (%s = 'operator' AND s.operator_id = %s))
    """, (proof_id, account["role"], account["role"], account["id"])).fetchone()
    if proof is None:
        raise HTTPException(404, "Proof not found.")
    return Response(
        content=proof["content"], media_type="application/octet-stream",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(proof['filename'], safe='')}",
                 "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"},
    )


@router.post("/admin/reviews/{target}/{revision_id}", status_code=204)
def decide_review(target: TARGET, revision_id: UUID, payload: ReviewDecisionInput, admin: Admin, db: Db) -> None:
    apply_listing_decision(db, target, revision_id, payload, admin["id"])
    db.commit()


def apply_listing_decision(
    db: Connection, target: TARGET, revision_id: UUID, payload: ReviewDecisionInput,
    admin_id: UUID | None, *, appeal: bool = False, verification: dict | None = None,
) -> None:
    parent, revisions, parent_column = revision_tables(target)
    listing = db.execute(sql.SQL("""
        SELECT p.id FROM {} p JOIN {} r ON p.id = r.{}
        WHERE r.id = %s AND p.archived_at IS NULL FOR UPDATE OF p
    """).format(parent, revisions, parent_column), (revision_id,)).fetchone()
    if listing is None:
        raise HTTPException(404, "Submission not found.")
    revision = db.execute(sql.SQL("SELECT * FROM {} WHERE id = %s").format(revisions), (revision_id,)).fetchone()
    verification_fk = sql.Identifier(f"{target}_revision_id")
    if not appeal and db.execute(sql.SQL("""
        SELECT 1 FROM listing_verifications WHERE {} = %s AND outcome = 'pending'
    """).format(verification_fk), (revision_id,)).fetchone():
        raise HTTPException(409, "Wait for the verification worker to finish.")
    if revision["approval_status"] not in REVIEW_STATES and not (appeal and revision["approval_status"] == "rejected"):
        raise HTTPException(409, "This submission has already been decided.")
    if payload.action == "start_review":
        db.execute(sql.SQL("UPDATE {} SET approval_status = 'under_review' WHERE id = %s").format(revisions), (revision_id,))
        audit(db, "listing_review_started", revision_id, admin_id)
    else:
        approved = payload.action == "approve"
        decision = "approved" if approved else "rejected"
        if approved:
            db.execute(sql.SQL("UPDATE {} SET is_published = false WHERE {} = %s AND is_published")
                       .format(revisions, parent_column), (listing["id"],))
        db.execute(sql.SQL("UPDATE {} SET approval_status = %s, is_published = %s WHERE id = %s")
                   .format(revisions), (decision, approved, revision_id))
        if approved and target == "charger" and revision["proposed_schedule"]:
            charger_id = listing["id"]
            db.execute("DELETE FROM charger_operating_hours WHERE charger_id = %s", (charger_id,))
            with db.cursor() as cursor:
                cursor.executemany("""
                    INSERT INTO charger_operating_hours (id, charger_id, weekday, opens_at, closes_at)
                    VALUES (%s, %s, %s, %s, %s)
                """, [(uuid4(), charger_id, row.weekday, row.opens_at, row.closes_at) for row in
                      map(HoursInput.model_validate, revision["proposed_schedule"])])
        if approved and target == "charger":
            db.execute("UPDATE chargers SET availability_status = 'active' WHERE id = %s AND availability_status = 'suspended'",
                       (listing["id"],))
        db.execute("""
            INSERT INTO approval_decisions (id, station_revision_id, charger_revision_id, actor_type, admin_id, decision, reason)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        """, (uuid4(), revision_id if target == "station" else None, revision_id if target == "charger" else None,
              "admin" if admin_id else "ai", admin_id, decision, payload.reason or "Approved after manual review."))
        station_id = listing["id"] if target == "station" else db.execute(
            "SELECT station_id FROM chargers WHERE id = %s", (listing["id"],)
        ).fetchone()["station_id"]
        owner = db.execute("SELECT operator_id FROM stations WHERE id = %s", (station_id,)).fetchone()
        notify(db, owner["operator_id"], f"listing:{revision_id}:{decision}",
               f"Your {target} submission was {decision}. {payload.reason}".strip(), f"/operator/stations/{station_id}")
        audit(db, f"listing_{decision}", revision_id, admin_id, payload.reason,
              verification, automated=admin_id is None)
