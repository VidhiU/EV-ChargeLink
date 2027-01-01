from datetime import time
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field, StringConstraints, model_validator
from psycopg import sql
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from app.auth import Admin, CurrentAccount, Driver, Operator, require_development
from app.database import Connection, Db, Row
from app.evidence import (ChargerProof, DocumentType, EvidenceCheck, EvidenceFile, SampleProof, StationProof,
                          automatic_operator_verification, capture_verifications, decode_proof,
                          operator_verification_findings, private_download, required_ai_documents)
from app.events import audit, notify, notify_admins
from app.gallery import GalleryChanges, gallery_by_revision, gallery_requires_review, save_gallery
from app.listing_checks import TechnicalCheck
from app.schemas import ContactEmail, DriverProfile, GalleryPhoto, Phone, VehicleSummary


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
    email: ContactEmail | None = None
    phone: Phone | None = None


def validate_listing_proofs(proof: SampleProof | None, documents: list[StationProof] | list[ChargerProof]) -> None:
    if proof is not None and documents:
        raise ValueError("Use categorized documents or the older sample proof for a submission.")
    if len({document.document_type for document in documents}) != len(documents):
        raise ValueError("Attach one file per document type.")


class StationInput(GalleryChanges):
    name: Name
    station_type: Literal["authorized", "private"]
    address: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    public_area: Name
    latitude: Decimal = Field(ge=-90, le=90, decimal_places=6)
    longitude: Decimal = Field(ge=-180, le=180, decimal_places=6)
    facilities: list[Name] = Field(default_factory=list, max_length=12)
    proof: SampleProof | None = None
    documents: list[StationProof] = Field(default_factory=list, max_length=2)

    @model_validator(mode="after")
    def distinct_documents(self):
        validate_listing_proofs(self.proof, self.documents)
        return self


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
    documents: list[ChargerProof] = Field(default_factory=list, max_length=2)

    @model_validator(mode="after")
    def disjoint_hours(self):
        intervals = sorted(self.schedule, key=lambda item: (item.weekday, item.opens_at))
        for previous, current in zip(intervals, intervals[1:]):
            if previous.weekday == current.weekday and (previous.closes_at or time.max) > current.opens_at:
                raise ValueError("Operating intervals on the same day must not overlap.")
        return self

    @model_validator(mode="after")
    def distinct_documents(self):
        validate_listing_proofs(self.proof, self.documents)
        return self


class SetupInput(BaseModel):
    station: StationInput
    charger: ChargerInput | None = None
    chargers: list[ChargerInput] | None = Field(default=None, min_length=1, max_length=10)

    @model_validator(mode="after")
    def one_charger_format(self):
        if (self.charger is None) == (self.chargers is None):
            raise ValueError("Provide either one charger or a list of up to ten chargers.")
        return self

    def charger_items(self) -> list[ChargerInput]:
        if self.chargers is not None:
            return self.chargers
        assert self.charger is not None
        return [self.charger]


class ChargerBatchInput(BaseModel):
    chargers: list[ChargerInput] = Field(min_length=1, max_length=10)


class ChargerBatchResult(BaseModel):
    ids: list[UUID]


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
    verification_mode: str | None = None
    confidence: int | None = None
    findings: list[str] = Field(default_factory=list)
    documents: list[EvidenceFile] = Field(default_factory=list)
    operator_documents: list[EvidenceFile] = Field(default_factory=list)
    required_documents: list[DocumentType] = Field(default_factory=list)
    checks: list[EvidenceCheck] = Field(default_factory=list)
    technical_checks: list[TechnicalCheck] = Field(default_factory=list)
    photos: list[GalleryPhoto] = Field(default_factory=list)


class ListingEvidence(BaseModel):
    id: UUID
    target: TARGET
    name: str
    status: str
    submitted_at: str
    verification_outcome: str | None
    verification_mode: str | None = None
    checks: list[EvidenceCheck] = Field(default_factory=list)
    technical_checks: list[TechnicalCheck] = Field(default_factory=list)
    findings: list[str] = Field(default_factory=list)
    documents: list[EvidenceFile]
    operator_documents: list[EvidenceFile]
    required_documents: list[DocumentType]
    photos: list[GalleryPhoto] = Field(default_factory=list)


class ReviewDecisionInput(BaseModel):
    action: Literal["approve", "reject", "start_review"]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""

    @model_validator(mode="after")
    def rejection_needs_reason(self):
        if self.action == "reject" and not self.reason:
            raise ValueError("Enter a reason for rejecting this submission.")
        return self


@router.get("/driver/profile")
def get_driver_profile(driver: Driver, db: Db) -> DriverProfile:
    row = db.execute("SELECT display_name, phone, email FROM accounts WHERE id = %s", (driver["id"],)).fetchone()
    return DriverProfile.model_validate(row)


@router.patch("/driver/profile", status_code=204)
def update_driver_profile(payload: DriverProfileInput, driver: Driver, db: Db) -> None:
    if "email" in payload.model_fields_set and (payload.email or "").lower() != driver["email"]:
        raise HTTPException(422, "Your registered sign-in email cannot be changed from your profile.")
    try:
        db.execute("""
            UPDATE accounts SET display_name = %s, phone = CASE WHEN %s THEN %s ELSE phone END WHERE id = %s
        """, (payload.display_name, "phone" in payload.model_fields_set, payload.phone, driver["id"]))
    except UniqueViolation as exc:
        raise HTTPException(409, "That phone number is already associated with an account.") from exc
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


def lock_owned_charger(db: Connection, operator_id: UUID, station_id: UUID, charger_id: UUID) -> None:
    if not db.execute("""
        SELECT c.id FROM chargers c JOIN stations s ON s.id = c.station_id
        WHERE c.id = %s AND s.id = %s AND s.operator_id = %s AND c.archived_at IS NULL AND s.archived_at IS NULL
        FOR UPDATE OF c
    """, (charger_id, station_id, operator_id)).fetchone():
        raise HTTPException(404, "Charger not found.")


def save_proofs(db: Connection, proof: SampleProof | None, documents: list[StationProof] | list[ChargerProof],
                target: TARGET, revision_id: UUID) -> None:
    if proof is None and not documents:
        return
    require_development()
    samples = [(document.document_type, document) for document in documents]
    if proof is not None:
        samples.append(("legacy_sample", proof))
    for document_type, sample in samples:
        db.execute("""
            INSERT INTO submission_proofs (id, station_revision_id, charger_revision_id, filename, content, document_type)
            VALUES (%s,%s,%s,%s,%s,%s)
        """, (uuid4(), revision_id if target == "station" else None, revision_id if target == "charger" else None,
              sample.filename, decode_proof(sample), document_type))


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


def latest_revision_id(db: Connection, target: TARGET, parent_id: UUID) -> UUID | None:
    _, revisions, parent_column = revision_tables(target)
    previous = db.execute(sql.SQL("""
        SELECT id FROM {} WHERE {} = %s ORDER BY created_at DESC, id DESC LIMIT 1
    """).format(revisions, parent_column), (parent_id,)).fetchone()
    return previous["id"] if previous else None


def insert_station_revision(db: Connection, station_id: UUID, payload: StationInput, state: str) -> UUID:
    previous = latest_revision_id(db, "station", station_id)
    revision = uuid4()
    db.execute("""
        INSERT INTO station_revisions (id, station_id, name, station_type, address, public_area,
                                       latitude, longitude, facilities, approval_status)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    """, (revision, station_id, payload.name, payload.station_type, payload.address, payload.public_area,
          payload.latitude, payload.longitude, Jsonb(payload.facilities), state))
    save_proofs(db, payload.proof, payload.documents, "station", revision)
    save_gallery(db, revision, previous, payload)
    return revision


def insert_charger_revision(db: Connection, charger_id: UUID, payload: ChargerInput, state: str) -> UUID:
    revision = uuid4()
    db.execute("""
        INSERT INTO charger_revisions (id, charger_id, charger_type, connector_type, power_kw,
                                       price_per_hour_paise, proposed_schedule, approval_status)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
    """, (revision, charger_id, payload.charger_type, payload.connector_type, payload.power_kw,
          payload.price_per_hour_paise, Jsonb([row.model_dump(mode="json") for row in payload.schedule]), state))
    save_proofs(db, payload.proof, payload.documents, "charger", revision)
    return revision


def insert_chargers(db: Connection, station_id: UUID, chargers: list[ChargerInput]) -> list[tuple[UUID, UUID]]:
    created = []
    for payload in chargers:
        charger_id = uuid4()
        db.execute("INSERT INTO chargers (id, station_id) VALUES (%s, %s)", (charger_id, station_id))
        created.append((charger_id, insert_charger_revision(db, charger_id, payload, "submitted")))
    return created


def create_station_records(db: Connection, operator_id: UUID, payload: SetupInput) -> UUID:
    if not db.execute("SELECT 1 FROM operator_profiles WHERE account_id = %s", (operator_id,)).fetchone():
        raise HTTPException(409, "This operator has no business profile.")
    station = uuid4()
    db.execute("INSERT INTO stations (id, operator_id) VALUES (%s, %s)", (station, operator_id))
    revision = insert_station_revision(db, station, payload.station, "submitted")
    chargers = insert_chargers(db, station, payload.charger_items())
    revisions: list[tuple[TARGET, UUID]] = [("station", revision)]
    revisions.extend(("charger", rev) for _, rev in chargers)
    capture_verifications(db, operator_id, station, revisions, gallery_review_required=gallery_requires_review(db, revision))
    if not automatic_operator_verification():
        notify_admins(db, f"listing:new:{station}", "A new station and its chargers need review.", "/admin/reviews")
    return station


@router.post("/operator/stations", status_code=201)
def create_station(payload: SetupInput, operator: Operator, db: Db) -> SubmissionResult:
    station = create_station_records(db, operator["id"], payload)
    db.commit()
    return SubmissionResult(id=station)


def submit_station_revision(db: Connection, operator_id: UUID, station_id: UUID, payload: StationInput, *,
                            base_revision_id: UUID | None = None) -> UUID:
    owned_station(db, operator_id, station_id, lock=True)
    if base_revision_id is not None and latest_revision_id(db, "station", station_id) != base_revision_id:
        raise HTTPException(409, "The station has a newer revision. Start a new draft from the current station before submitting.")
    revision = insert_station_revision(db, station_id, payload, next_submission_state(db, "station", station_id))
    capture_verifications(db, operator_id, station_id, [("station", revision)], gallery_review_required=gallery_requires_review(db, revision))
    if not automatic_operator_verification():
        notify_admins(db, f"listing:station:{uuid4()}", "A station revision needs review.", "/admin/reviews")
    return revision


@router.post("/operator/stations/{station_id}/revisions", status_code=201)
def revise_station(station_id: UUID, payload: StationInput, operator: Operator, db: Db) -> SubmissionResult:
    submit_station_revision(db, operator["id"], station_id, payload)
    db.commit()
    return SubmissionResult(id=station_id)


def submit_new_chargers(db: Connection, operator_id: UUID, station_id: UUID, chargers: list[ChargerInput]) -> list[UUID]:
    owned_station(db, operator_id, station_id, lock=True)
    created = insert_chargers(db, station_id, chargers)
    capture_verifications(db, operator_id, station_id, [("charger", revision) for _, revision in created])
    message = "A new charger needs review." if len(created) == 1 else f"{len(created)} new chargers need review."
    if not automatic_operator_verification():
        notify_admins(db, f"listing:new:{created[0][0]}", message, "/admin/reviews")
    return [charger_id for charger_id, _ in created]


@router.post("/operator/stations/{station_id}/chargers", status_code=201)
def add_charger(station_id: UUID, payload: ChargerInput, operator: Operator, db: Db) -> SubmissionResult:
    ids = submit_new_chargers(db, operator["id"], station_id, [payload])
    db.commit()
    return SubmissionResult(id=ids[0])


@router.post("/operator/stations/{station_id}/chargers/batch", status_code=201)
def add_charger_batch(station_id: UUID, payload: ChargerBatchInput, operator: Operator, db: Db) -> ChargerBatchResult:
    ids = submit_new_chargers(db, operator["id"], station_id, payload.chargers)
    db.commit()
    return ChargerBatchResult(ids=ids)


def submit_charger_revision(db: Connection, operator_id: UUID, station_id: UUID, charger_id: UUID, payload: ChargerInput, *,
                            base_revision_id: UUID | None = None) -> UUID:
    lock_owned_charger(db, operator_id, station_id, charger_id)
    if base_revision_id is not None and latest_revision_id(db, "charger", charger_id) != base_revision_id:
        raise HTTPException(409, "The charger has a newer revision. Start a new draft from the current charger before submitting.")
    revision = insert_charger_revision(db, charger_id, payload, next_submission_state(db, "charger", charger_id))
    capture_verifications(db, operator_id, station_id, [("charger", revision)])
    if not automatic_operator_verification():
        notify_admins(db, f"listing:charger:{uuid4()}", "A charger revision needs review.", "/admin/reviews")
    return revision


@router.post("/operator/stations/{station_id}/chargers/{charger_id}/revisions", status_code=201)
def revise_charger(station_id: UUID, charger_id: UUID, payload: ChargerInput, operator: Operator, db: Db) -> SubmissionResult:
    submit_charger_revision(db, operator["id"], station_id, charger_id, payload)
    db.commit()
    return SubmissionResult(id=charger_id)


def attach_review_evidence(db: Connection, rows: list[Row]) -> None:
    if not rows:
        return
    by_revision = {row["id"]: row for row in rows}
    by_verification = {row["verification_id"]: row for row in rows if row["verification_id"]}
    galleries = gallery_by_revision(db, [row["id"] for row in rows if row["target"] == "station"])
    for row in rows:
        row.update(documents=[], operator_documents=[], photos=galleries.get(row["id"], []))
    for proof in db.execute("""
        SELECT id, coalesce(station_revision_id, charger_revision_id) AS revision_id, filename, document_type, created_at
        FROM submission_proofs WHERE station_revision_id = ANY(%s) OR charger_revision_id = ANY(%s)
        ORDER BY created_at, id
    """, (list(by_revision), list(by_revision))):
        by_revision[proof["revision_id"]]["documents"].append(EvidenceFile.model_validate(proof))
    if by_verification:
        for proof in db.execute("""
            SELECT assignment.verification_id, d.id, d.filename, d.document_type, d.created_at
            FROM verification_operator_documents assignment JOIN operator_documents d ON d.id = assignment.document_id
            WHERE assignment.verification_id = ANY(%s) ORDER BY d.created_at, d.id
        """, (list(by_verification),)):
            by_verification[proof["verification_id"]]["operator_documents"].append(EvidenceFile.model_validate(proof))


@router.get("/operator/stations/{station_id}/evidence")
def listing_evidence(station_id: UUID, operator: Operator, db: Db) -> list[ListingEvidence]:
    owned_station(db, operator["id"], station_id)
    rows = db.execute("""
        SELECT r.id, 'station' AS target, r.name, r.approval_status AS status, r.created_at,
               v.id AS verification_id, v.outcome AS verification_outcome,
               v.rules_snapshot->>'verification_mode' AS verification_mode,
               coalesce(v.findings, '[]'::jsonb) AS findings, v.rules_snapshot, coalesce(v.checks, '[]'::jsonb) AS checks,
               coalesce(v.rules_snapshot->'required_documents', '[]'::jsonb) AS required_documents,
               coalesce(v.technical_checks, '[]'::jsonb) AS technical_checks
        FROM station_revisions r LEFT JOIN listing_verifications v ON v.station_revision_id = r.id
        WHERE r.station_id = %s
        UNION ALL
        SELECT r.id, 'charger', concat(r.connector_type, ' charger'), r.approval_status, r.created_at,
               v.id, v.outcome, v.rules_snapshot->>'verification_mode', coalesce(v.findings, '[]'::jsonb), v.rules_snapshot, coalesce(v.checks, '[]'::jsonb),
               coalesce(v.rules_snapshot->'required_documents', '[]'::jsonb), coalesce(v.technical_checks, '[]'::jsonb)
        FROM charger_revisions r JOIN chargers c ON c.id = r.charger_id
        LEFT JOIN listing_verifications v ON v.charger_revision_id = r.id
        WHERE c.station_id = %s ORDER BY created_at DESC, id DESC
    """, (station_id, station_id)).fetchall()
    attach_review_evidence(db, rows)
    for row in rows:
        row["findings"] = operator_verification_findings(row)
    return [ListingEvidence(**row, submitted_at=row["created_at"].isoformat()) for row in rows]


@router.get("/admin/reviews")
def review_queue(_: Admin, db: Db) -> list[ReviewItem]:
    rows = db.execute("""
        SELECT r.id, 'station' AS target, r.name, o.name AS operator_name, r.approval_status AS status,
               r.created_at, jsonb_build_object('Type', r.station_type, 'Address', r.address,
                     'Coordinates', concat(r.latitude, ', ', r.longitude)) AS details,
               v.id AS verification_id, v.outcome AS verification_outcome, v.confidence,
               v.rules_snapshot->>'verification_mode' AS verification_mode,
               coalesce(v.findings, '[]'::jsonb) AS findings,
               coalesce(v.rules_snapshot->'required_documents', '[]'::jsonb) AS required_documents,
               coalesce(v.checks, '[]'::jsonb) AS checks, coalesce(v.technical_checks, '[]'::jsonb) AS technical_checks
        FROM station_revisions r JOIN stations s ON s.id = r.station_id
        JOIN operator_profiles o ON o.account_id = s.operator_id
        LEFT JOIN listing_verifications v ON v.station_revision_id = r.id
        WHERE s.archived_at IS NULL AND r.approval_status = ANY(%s) AND v.outcome IS DISTINCT FROM 'pending'
        UNION ALL
        SELECT r.id, 'charger', concat(sr.name, ' — ', r.connector_type, ' charger'), o.name,
               r.approval_status, r.created_at,
               jsonb_build_object('Connector', r.connector_type, 'Charger', concat(r.charger_type, ' · ', r.power_kw, ' kW'),
                                  'Hourly rate', concat('₹', to_char(r.price_per_hour_paise / 100.0, 'FM999999990.00'))),
               v.id, v.outcome, v.confidence, v.rules_snapshot->>'verification_mode', coalesce(v.findings, '[]'::jsonb),
               coalesce(v.rules_snapshot->'required_documents', '[]'::jsonb), coalesce(v.checks, '[]'::jsonb),
               coalesce(v.technical_checks, '[]'::jsonb)
        FROM charger_revisions r JOIN chargers c ON c.id = r.charger_id
        JOIN stations s ON s.id = c.station_id JOIN operator_profiles o ON o.account_id = s.operator_id
        JOIN LATERAL (SELECT name FROM station_revisions WHERE station_id = s.id ORDER BY created_at DESC, id DESC LIMIT 1) sr ON true
        LEFT JOIN listing_verifications v ON v.charger_revision_id = r.id
        WHERE s.archived_at IS NULL AND c.archived_at IS NULL AND r.approval_status = ANY(%s)
          AND v.outcome IS DISTINCT FROM 'pending'
        ORDER BY created_at, id
    """, (list(REVIEW_STATES), list(REVIEW_STATES))).fetchall()
    attach_review_evidence(db, rows)
    return [ReviewItem(**row, submitted_at=row["created_at"].isoformat(),
                       proof=ProofSummary(id=row["documents"][0].id, filename=row["documents"][0].filename)
                       if row["documents"] else None) for row in rows]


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
    return private_download(proof)


@router.post("/admin/reviews/{target}/{revision_id}", status_code=204)
def decide_review(target: TARGET, revision_id: UUID, payload: ReviewDecisionInput, admin: Admin, db: Db) -> None:
    apply_listing_decision(db, target, revision_id, payload.action, payload.reason, admin["id"])
    db.commit()


def apply_listing_decision(
    db: Connection, target: TARGET, revision_id: UUID, action: Literal["approve", "reject", "start_review"], reason: str,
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
    if appeal and latest_revision_id(db, target, listing["id"]) != revision_id:
        raise HTTPException(409, "This appeal refers to an older submission.")
    eligible_states = ("rejected",) if appeal else REVIEW_STATES
    if revision["approval_status"] not in eligible_states:
        raise HTTPException(409, "This submission has already been decided.")
    if action == "approve" and automatic_operator_verification():
        # Older pending submissions must also have captured the operator's required
        # documents. The historical published revisions and transactions stay intact.
        station_id = listing["id"] if target == "station" else db.execute(
            "SELECT station_id FROM chargers WHERE id=%s", (listing["id"],)).fetchone()["station_id"]
        profile = db.execute("""
            SELECT p.operator_type FROM stations s JOIN operator_profiles p ON p.account_id=s.operator_id WHERE s.id=%s
        """, (station_id,)).fetchone()
        docs = db.execute(sql.SQL("""
            SELECT d.document_type FROM verification_operator_documents m JOIN operator_documents d ON d.id=m.document_id
            JOIN listing_verifications v ON v.id=m.verification_id WHERE v.{}=%s
        """).format(verification_fk), (revision_id,)).fetchall()
        if not set(required_ai_documents(profile["operator_type"])).issubset({row["document_type"] for row in docs}):
            raise HTTPException(409, "Required operator documents were missing at submission. Ask the operator to upload the documents and resubmit.")
    if action == "start_review":
        db.execute(sql.SQL("UPDATE {} SET approval_status = 'under_review' WHERE id = %s").format(revisions), (revision_id,))
        audit(db, "listing_review_started", revision_id, admin_id)
    else:
        approved = action == "approve"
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
              "admin" if admin_id else "ai", admin_id, decision, reason or "Approved after manual review."))
        station_id = listing["id"] if target == "station" else db.execute(
            "SELECT station_id FROM chargers WHERE id = %s", (listing["id"],)
        ).fetchone()["station_id"]
        owner = db.execute("SELECT operator_id FROM stations WHERE id = %s", (station_id,)).fetchone()
        notify(db, owner["operator_id"], f"listing:{revision_id}:{decision}",
               f"Your {target} submission was {decision}. {reason}".strip(), f"/operator/stations/{station_id}")
        audit(db, f"listing_{decision}", revision_id, admin_id, reason,
              verification, automated=admin_id is None)
