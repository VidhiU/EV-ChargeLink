from datetime import datetime
from decimal import Decimal
from re import fullmatch
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, StringConstraints, ValidationError, model_validator
from psycopg.types.json import Jsonb

from app.auth import Operator, require_development
from app.database import Connection, Db, Row
from app.evidence import ChargerDocument, ChargerProof, SampleProof, StationDocument, StationProof, decode_proof
from app.gallery import DraftGalleryPhoto, GalleryChanges, normalize_photo
from app.listings import CONNECTORS, ChargerInput, SetupInput, StationInput, SubmissionResult, create_station_records, validate_listing_proofs


router = APIRouter(tags=["station drafts"])
ShortValue = Annotated[str, StringConstraints(max_length=120)]
NumberValue = Annotated[str, StringConstraints(max_length=32)]
TimeValue = Annotated[str, StringConstraints(max_length=16)]
DRAFT_FILE_LIMIT = 8 * 1024 * 1024


class DraftStationFields(BaseModel):
    name: ShortValue = ""
    station_type: Literal["authorized", "private"] = "authorized"
    address: Annotated[str, StringConstraints(max_length=300)] = ""
    public_area: ShortValue = ""
    latitude: NumberValue = ""
    longitude: NumberValue = ""
    facilities: list[ShortValue] = Field(default_factory=list, max_length=12)


class DraftInterval(BaseModel):
    weekday: int = Field(ge=0, le=6)
    opens_at: TimeValue = ""
    closes_at: TimeValue | None = None


class DraftChargerFields(BaseModel):
    key: Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9-]+$", max_length=64)]
    charger_type: Literal["AC", "DC"] = "DC"
    connector_type: CONNECTORS = "CCS2"
    power_kw: NumberValue = ""
    price: NumberValue = ""
    schedule: list[DraftInterval] = Field(default_factory=list, max_length=28)


class DraftStation(DraftStationFields, GalleryChanges):
    documents: list[StationProof] = Field(default_factory=list, max_length=2)
    remove_documents: list[StationDocument] = Field(default_factory=list, max_length=2)


class DraftCharger(DraftChargerFields):
    documents: list[ChargerProof] = Field(default_factory=list, max_length=2)
    remove_documents: list[ChargerDocument] = Field(default_factory=list, max_length=2)


class DraftInput(BaseModel):
    version: int | None = Field(default=None, ge=1)
    station: DraftStation
    chargers: list[DraftCharger] = Field(min_length=1, max_length=10)

    @model_validator(mode="after")
    def distinct_items(self):
        if len({charger.key for charger in self.chargers}) != len(self.chargers):
            raise ValueError("Each charger in a draft must have a distinct key.")
        validate_listing_proofs(None, self.station.documents)
        for charger in self.chargers:
            validate_listing_proofs(None, charger.documents)
        return self


class DraftFileSummary(BaseModel):
    document_type: StationDocument | ChargerDocument
    filename: str


class DraftStationView(DraftStationFields):
    documents: list[DraftFileSummary]
    photos: list[DraftGalleryPhoto] = Field(default_factory=list)


class DraftChargerView(DraftChargerFields):
    documents: list[DraftFileSummary]


class DraftSummary(BaseModel):
    id: UUID
    name: str
    charger_count: int
    version: int
    updated_at: datetime


class DraftView(BaseModel):
    id: UUID
    version: int
    updated_at: datetime
    station: DraftStationView
    chargers: list[DraftChargerView]


def owned_draft(db: Connection, operator_id: UUID, draft_id: UUID, *, lock: bool = False) -> Row:
    row = db.execute("""
        SELECT * FROM station_setup_drafts WHERE id = %s AND operator_id = %s AND discarded_at IS NULL
    """ + (" FOR UPDATE" if lock else ""), (draft_id, operator_id)).fetchone()
    if row is None:
        raise HTTPException(404, "Station draft not found.")
    return row


def check_version(row: Row, version: int | None) -> None:
    if row["submitted_station_id"] is not None:
        raise HTTPException(409, "This draft has already been submitted.")
    if row["version"] != version:
        raise HTTPException(409, "This draft changed in another tab. Reload it before continuing.")


def merge_item(item: DraftStation | DraftCharger, previous: dict) -> dict:
    documents = {document["document_type"]: document for document in previous.get("documents", [])}
    for document_type in item.remove_documents:
        documents.pop(document_type, None)
    if item.documents:
        require_development()
    for document in item.documents:
        documents[document.document_type] = document.model_dump(mode="json")
    return {**item.model_dump(mode="json", exclude={"documents", "remove_documents", "photos", "remove_photo_slots"}),
            "documents": list(documents.values())}


def merge_content(payload: DraftInput, previous: dict) -> dict:
    previous_chargers = {charger["key"]: charger for charger in previous.get("chargers", [])}
    previous_station = previous.get("station", {})
    station = merge_item(payload.station, previous_station)
    photos = {photo["slot"]: photo for photo in previous_station.get("photos", [])}
    for slot in payload.station.remove_photo_slots:
        photos.pop(slot, None)
    for photo in payload.station.photos:
        normalize_photo(photo)
        photos[photo.slot] = photo.model_dump(mode="json")
    station["photos"] = [photos[slot] for slot in sorted(photos)]
    chargers = [merge_item(charger, previous_chargers.get(charger.key, {})) for charger in payload.chargers]
    size = sum(len(decode_proof(SampleProof.model_validate(document)))
               for item in [station, *chargers] for document in item["documents"])
    size += sum(len(decode_proof(SampleProof.model_validate(photo))) for photo in station["photos"])
    if size > DRAFT_FILE_LIMIT:
        raise HTTPException(422, "Combined draft samples and gallery photos must be no larger than 8 MB.")
    return {"station": station, "chargers": chargers}


def draft_view(row: Row) -> DraftView:
    content = row["content"]
    return DraftView(id=row["id"], version=row["version"], updated_at=row["updated_at"], station=content["station"],
                     chargers=content["chargers"])


def station_setup(content: dict) -> SetupInput:
    try:
        station = StationInput.model_validate(content["station"])
    except ValidationError as error:
        raise HTTPException(422, f"Station: {error.errors(include_input=False)[0]['msg']}") from error
    chargers = []
    for index, item in enumerate(content["chargers"], start=1):
        if not fullmatch(r"\d+(?:\.\d{1,2})?", item["price"]):
            raise HTTPException(422, f"Charger {index}: enter a valid hourly rate with at most two decimal places.")
        try:
            chargers.append(ChargerInput.model_validate({**item, "price_per_hour_paise": int(Decimal(item["price"]) * 100)}))
        except ValidationError as error:
            raise HTTPException(422, f"Charger {index}: {error.errors(include_input=False)[0]['msg']}") from error
    return SetupInput(station=station, chargers=chargers)


@router.get("/operator/station-drafts")
def list_drafts(operator: Operator, db: Db) -> list[DraftSummary]:
    return [DraftSummary.model_validate(row) for row in db.execute("""
        SELECT id, content->'station'->>'name' AS name, jsonb_array_length(content->'chargers') AS charger_count,
               version, updated_at FROM station_setup_drafts
        WHERE operator_id = %s AND discarded_at IS NULL AND submitted_station_id IS NULL
        ORDER BY updated_at DESC, id
    """, (operator["id"],))]


@router.post("/operator/station-drafts", status_code=201)
def create_draft(payload: DraftInput, operator: Operator, db: Db) -> DraftView:
    if not db.execute("SELECT 1 FROM operator_profiles WHERE account_id = %s", (operator["id"],)).fetchone():
        raise HTTPException(409, "This operator has no business profile.")
    content = merge_content(payload, {})
    row = db.execute("""
        INSERT INTO station_setup_drafts (id, operator_id, content) VALUES (%s, %s, %s) RETURNING *
    """, (uuid4(), operator["id"], Jsonb(content))).fetchone()
    db.commit()
    return draft_view(row)


@router.get("/operator/station-drafts/{draft_id}")
def get_draft(draft_id: UUID, operator: Operator, db: Db) -> DraftView:
    row = owned_draft(db, operator["id"], draft_id)
    if row["submitted_station_id"] is not None:
        raise HTTPException(404, "Station draft has already been submitted.")
    return draft_view(row)


@router.put("/operator/station-drafts/{draft_id}")
def save_draft(draft_id: UUID, payload: DraftInput, operator: Operator, db: Db) -> DraftView:
    row = owned_draft(db, operator["id"], draft_id, lock=True)
    check_version(row, payload.version)
    content = merge_content(payload, row["content"])
    updated = db.execute("""
        UPDATE station_setup_drafts SET content = %s, version = version + 1, updated_at = now()
        WHERE id = %s RETURNING *
    """, (Jsonb(content), draft_id)).fetchone()
    db.commit()
    return draft_view(updated)


@router.post("/operator/station-drafts/{draft_id}/submit", status_code=201)
def submit_draft(draft_id: UUID, payload: DraftInput, operator: Operator, db: Db) -> SubmissionResult:
    row = owned_draft(db, operator["id"], draft_id, lock=True)
    if row["submitted_station_id"] is not None:
        return SubmissionResult(id=row["submitted_station_id"])
    check_version(row, payload.version)
    content = merge_content(payload, row["content"])
    station = create_station_records(db, operator["id"], station_setup(content))
    db.execute("""
        UPDATE station_setup_drafts SET content = '{}'::jsonb, submitted_station_id = %s,
            version = version + 1, updated_at = now() WHERE id = %s
    """, (station, draft_id))
    db.commit()
    return SubmissionResult(id=station)


@router.delete("/operator/station-drafts/{draft_id}", status_code=204)
def discard_draft(draft_id: UUID, operator: Operator, db: Db, version: Annotated[int, Query(ge=1)]) -> None:
    row = owned_draft(db, operator["id"], draft_id, lock=True)
    check_version(row, version)
    db.execute("""
        UPDATE station_setup_drafts SET content = '{}'::jsonb, discarded_at = now(), version = version + 1,
            updated_at = now() WHERE id = %s
    """, (draft_id,))
    db.commit()
