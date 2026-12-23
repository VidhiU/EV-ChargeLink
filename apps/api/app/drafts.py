from collections.abc import Iterable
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
from app.gallery import DraftGalleryPhoto, GalleryChanges, gallery_by_revision, normalize_photo
from app.listings import (
    CONNECTORS, ChargerBatchResult, ChargerInput, SetupInput, StationInput, SubmissionResult,
    create_station_records, latest_revision_id, owned_station, submit_new_chargers, submit_station_revision,
    validate_listing_proofs,
)
from app.schemas import GalleryPhoto, PhotoSlot


router = APIRouter(tags=["station drafts"])
ShortValue = Annotated[str, StringConstraints(max_length=120)]
NumberValue = Annotated[str, StringConstraints(max_length=32)]
TimeValue = Annotated[str, StringConstraints(max_length=16)]
DraftChargerKey = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9-]+$", max_length=64)]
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
    charger_type: Literal["AC", "DC"] = "DC"
    connector_type: CONNECTORS = "CCS2"
    power_kw: NumberValue = ""
    price: NumberValue = ""
    schedule: list[DraftInterval] = Field(default_factory=list, max_length=28)


class DraftStation(DraftStationFields, GalleryChanges):
    documents: list[StationProof] = Field(default_factory=list, max_length=2)
    remove_documents: list[StationDocument] = Field(default_factory=list, max_length=2)


class DraftChargerChange(DraftChargerFields):
    documents: list[ChargerProof] = Field(default_factory=list, max_length=2)
    remove_documents: list[ChargerDocument] = Field(default_factory=list, max_length=2)

    @model_validator(mode="after")
    def validate_documents(self):
        validate_listing_proofs(None, self.documents)
        return self


class DraftCharger(DraftChargerChange):
    key: DraftChargerKey


class ChargerDraftInput(BaseModel):
    version: int | None = Field(default=None, ge=1)
    chargers: list[DraftCharger] = Field(min_length=1, max_length=10)

    @model_validator(mode="after")
    def distinct_items(self):
        if len({charger.key for charger in self.chargers}) != len(self.chargers):
            raise ValueError("Each charger in a draft must have a distinct key.")
        return self


class DraftInput(ChargerDraftInput):
    station: DraftStation

    @model_validator(mode="after")
    def station_proofs(self):
        validate_listing_proofs(None, self.station.documents)
        return self


class StationRevisionDraftInput(BaseModel):
    version: int | None = Field(default=None, ge=1)
    base_revision_id: UUID
    station: DraftStation

    @model_validator(mode="after")
    def station_proofs(self):
        validate_listing_proofs(None, self.station.documents)
        return self


class DraftFileSummary(BaseModel):
    document_type: StationDocument | ChargerDocument
    filename: str


class DraftStationView(DraftStationFields):
    documents: list[DraftFileSummary]
    photos: list[DraftGalleryPhoto] = Field(default_factory=list)


class DraftChargerChangeView(DraftChargerFields):
    documents: list[DraftFileSummary]


class DraftChargerView(DraftChargerChangeView):
    key: DraftChargerKey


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


class ChargerDraftSummary(BaseModel):
    id: UUID
    version: int
    updated_at: datetime
    charger_count: int


class ChargerDraftView(ChargerDraftSummary):
    chargers: list[DraftChargerView]


class StationRevisionDraftSummary(BaseModel):
    id: UUID
    base_revision_id: UUID
    version: int
    updated_at: datetime
    name: str


class StationRevisionDraftView(StationRevisionDraftSummary):
    station: DraftStationView
    base_photos: list[GalleryPhoto]
    remove_photo_slots: list[PhotoSlot]


def owned_draft(db: Connection, operator_id: UUID, draft_id: UUID, *, lock: bool = False) -> Row:
    row = db.execute("""
        SELECT * FROM station_setup_drafts WHERE id = %s AND operator_id = %s AND discarded_at IS NULL
    """ + (" FOR UPDATE" if lock else ""), (draft_id, operator_id)).fetchone()
    if row is None:
        raise HTTPException(404, "Station draft not found.")
    return row


def check_version(current: int, version: int | None, *, submitted: bool) -> None:
    if submitted:
        raise HTTPException(409, "This draft has already been submitted.")
    if current != version:
        raise HTTPException(409, "This draft changed in another tab. Reload it before continuing.")


def merge_item(item: DraftStation | DraftChargerChange, previous: dict) -> dict:
    documents = {document["document_type"]: document for document in previous.get("documents", [])}
    for document_type in item.remove_documents:
        documents.pop(document_type, None)
    if item.documents:
        require_development()
    for document in item.documents:
        documents[document.document_type] = document.model_dump(mode="json")
    return {**item.model_dump(mode="json", exclude={"documents", "remove_documents", "photos", "remove_photo_slots"}),
            "documents": list(documents.values())}


def merge_chargers(chargers: list[DraftCharger], previous: list[dict]) -> list[dict]:
    previous_chargers = {charger["key"]: charger for charger in previous}
    return [merge_item(charger, previous_chargers.get(charger.key, {})) for charger in chargers]


def check_draft_size(files: Iterable[dict]) -> None:
    size = sum(len(decode_proof(SampleProof.model_validate(file))) for file in files)
    if size > DRAFT_FILE_LIMIT:
        raise HTTPException(422, "Combined draft samples and gallery photos must be no larger than 8 MB.")


def merge_station(item: DraftStation, previous: dict) -> dict:
    station = merge_item(item, previous)
    photos = {photo["slot"]: photo for photo in previous.get("photos", [])}
    removed_slots = item.remove_photo_slots if "remove_photo_slots" in item.model_fields_set else previous.get("remove_photo_slots", [])
    for slot in removed_slots:
        photos.pop(slot, None)
    for photo in item.photos:
        normalize_photo(photo)
        photos[photo.slot] = photo.model_dump(mode="json")
    station["photos"] = [photos[slot] for slot in sorted(photos)]
    station["remove_photo_slots"] = sorted(set(removed_slots) - photos.keys())
    return station


def merge_content(payload: DraftInput, previous: dict) -> dict:
    station = merge_station(payload.station, previous.get("station", {}))
    chargers = merge_chargers(payload.chargers, previous.get("chargers", []))
    documents = [document for item in [station, *chargers] for document in item["documents"]]
    check_draft_size(documents + station["photos"])
    return {"station": station, "chargers": chargers}


def draft_view(row: Row) -> DraftView:
    content = row["content"]
    return DraftView(id=row["id"], version=row["version"], updated_at=row["updated_at"], station=content["station"],
                     chargers=content["chargers"])


def charger_input(item: dict, label: str = "Charger") -> ChargerInput:
    if not fullmatch(r"\d+(?:\.\d{1,2})?", item["price"]):
        raise HTTPException(422, f"{label}: enter a valid hourly rate with at most two decimal places.")
    try:
        return ChargerInput.model_validate({**item, "price_per_hour_paise": int(Decimal(item["price"]) * 100)})
    except ValidationError as error:
        raise HTTPException(422, f"{label}: {error.errors(include_input=False)[0]['msg']}") from error


def charger_inputs(items: list[dict]) -> list[ChargerInput]:
    return [charger_input(item, f"Charger {index}") for index, item in enumerate(items, start=1)]


def station_input(content: dict) -> StationInput:
    try:
        return StationInput.model_validate(content)
    except ValidationError as error:
        raise HTTPException(422, f"Station: {error.errors(include_input=False)[0]['msg']}") from error


def station_setup(content: dict) -> SetupInput:
    return SetupInput(station=station_input(content["station"]), chargers=charger_inputs(content["chargers"]))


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
    check_version(row["version"], payload.version, submitted=row["submitted_station_id"] is not None)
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
    check_version(row["version"], payload.version, submitted=False)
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
    check_version(row["version"], version, submitted=row["submitted_station_id"] is not None)
    db.execute("""
        UPDATE station_setup_drafts SET content = '{}'::jsonb, discarded_at = now(), version = version + 1,
            updated_at = now() WHERE id = %s
    """, (draft_id,))
    db.commit()


def owned_charger_draft(db: Connection, operator_id: UUID, station_id: UUID, draft_id: UUID, *, lock: bool = False) -> Row:
    row = db.execute("""
        SELECT d.* FROM charger_batch_drafts d JOIN stations s ON s.id = d.station_id
        WHERE d.id = %s AND d.operator_id = %s AND d.station_id = %s
          AND s.operator_id = d.operator_id AND s.archived_at IS NULL AND d.discarded_at IS NULL
    """ + (" FOR UPDATE OF d" if lock else ""), (draft_id, operator_id, station_id)).fetchone()
    if row is None:
        raise HTTPException(404, "Charger draft not found.")
    return row


def charger_draft_view(row: Row) -> ChargerDraftView:
    return ChargerDraftView(id=row["id"], version=row["version"], updated_at=row["updated_at"],
                            charger_count=len(row["chargers"]), chargers=row["chargers"])


def charger_draft_content(payload: ChargerDraftInput, previous: list[dict]) -> list[dict]:
    chargers = merge_chargers(payload.chargers, previous)
    check_draft_size(document for charger in chargers for document in charger["documents"])
    return chargers


@router.get("/operator/stations/{station_id}/charger-drafts")
def list_charger_drafts(station_id: UUID, operator: Operator, db: Db) -> list[ChargerDraftSummary]:
    owned_station(db, operator["id"], station_id)
    return [ChargerDraftSummary.model_validate(row) for row in db.execute("""
        SELECT id, version, updated_at, jsonb_array_length(chargers) AS charger_count FROM charger_batch_drafts
        WHERE station_id = %s AND operator_id = %s AND submitted_charger_ids IS NULL AND discarded_at IS NULL
        ORDER BY updated_at DESC, id
    """, (station_id, operator["id"]))]


@router.post("/operator/stations/{station_id}/charger-drafts", status_code=201)
def create_charger_draft(station_id: UUID, payload: ChargerDraftInput, operator: Operator, db: Db) -> ChargerDraftView:
    owned_station(db, operator["id"], station_id, lock=True)
    chargers = charger_draft_content(payload, [])
    row = db.execute("""
        INSERT INTO charger_batch_drafts (id, station_id, operator_id, chargers) VALUES (%s, %s, %s, %s) RETURNING *
    """, (uuid4(), station_id, operator["id"], Jsonb(chargers))).fetchone()
    db.commit()
    return charger_draft_view(row)


@router.get("/operator/stations/{station_id}/charger-drafts/{draft_id}")
def get_charger_draft(station_id: UUID, draft_id: UUID, operator: Operator, db: Db) -> ChargerDraftView:
    row = owned_charger_draft(db, operator["id"], station_id, draft_id)
    if row["submitted_charger_ids"] is not None:
        raise HTTPException(404, "Charger draft has already been submitted.")
    return charger_draft_view(row)


@router.put("/operator/stations/{station_id}/charger-drafts/{draft_id}")
def save_charger_draft(station_id: UUID, draft_id: UUID, payload: ChargerDraftInput, operator: Operator, db: Db) -> ChargerDraftView:
    row = owned_charger_draft(db, operator["id"], station_id, draft_id, lock=True)
    check_version(row["version"], payload.version, submitted=row["submitted_charger_ids"] is not None)
    chargers = charger_draft_content(payload, row["chargers"])
    updated = db.execute("""
        UPDATE charger_batch_drafts SET chargers = %s, version = version + 1, updated_at = now()
        WHERE id = %s RETURNING *
    """, (Jsonb(chargers), draft_id)).fetchone()
    db.commit()
    return charger_draft_view(updated)


@router.post("/operator/stations/{station_id}/charger-drafts/{draft_id}/submit", status_code=201)
def submit_charger_draft(station_id: UUID, draft_id: UUID, payload: ChargerDraftInput, operator: Operator, db: Db) -> ChargerBatchResult:
    row = owned_charger_draft(db, operator["id"], station_id, draft_id, lock=True)
    if row["submitted_charger_ids"] is not None:
        return ChargerBatchResult(ids=row["submitted_charger_ids"])
    check_version(row["version"], payload.version, submitted=False)
    chargers = charger_inputs(charger_draft_content(payload, row["chargers"]))
    ids = submit_new_chargers(db, operator["id"], station_id, chargers)
    db.execute("""
        UPDATE charger_batch_drafts SET chargers = '[]'::jsonb, submitted_charger_ids = %s,
            version = version + 1, updated_at = now() WHERE id = %s
    """, (ids, draft_id))
    db.commit()
    return ChargerBatchResult(ids=ids)


@router.delete("/operator/stations/{station_id}/charger-drafts/{draft_id}", status_code=204)
def discard_charger_draft(station_id: UUID, draft_id: UUID, operator: Operator, db: Db, version: Annotated[int, Query(ge=1)]) -> None:
    row = owned_charger_draft(db, operator["id"], station_id, draft_id, lock=True)
    check_version(row["version"], version, submitted=row["submitted_charger_ids"] is not None)
    db.execute("""
        UPDATE charger_batch_drafts SET chargers = '[]'::jsonb, discarded_at = now(), version = version + 1,
            updated_at = now() WHERE id = %s
    """, (draft_id,))
    db.commit()


def owned_revision_draft(db: Connection, operator_id: UUID, station_id: UUID, draft_id: UUID, *, lock: bool = False) -> Row:
    row = db.execute("""
        SELECT d.* FROM station_revision_drafts d JOIN stations s ON s.id = d.station_id
        WHERE d.id = %s AND d.operator_id = %s AND d.station_id = %s
          AND s.operator_id = d.operator_id AND s.archived_at IS NULL AND d.discarded_at IS NULL
    """ + (" FOR UPDATE OF d" if lock else ""), (draft_id, operator_id, station_id)).fetchone()
    if row is None:
        raise HTTPException(404, "Station change draft not found.")
    return row


def revision_draft_view(db: Connection, row: Row) -> StationRevisionDraftView:
    content = row["content"]
    base = row["base_revision_id"]
    return StationRevisionDraftView(**row, name=content["name"], station=content,
                                    base_photos=gallery_by_revision(db, [base]).get(base, []),
                                    remove_photo_slots=content["remove_photo_slots"])


def revision_draft_content(payload: StationRevisionDraftInput, previous: dict) -> dict:
    station = merge_station(payload.station, previous)
    check_draft_size(station["documents"] + station["photos"])
    return station


@router.get("/operator/stations/{station_id}/revision-drafts")
def list_revision_drafts(station_id: UUID, operator: Operator, db: Db) -> list[StationRevisionDraftSummary]:
    owned_station(db, operator["id"], station_id)
    return [StationRevisionDraftSummary.model_validate(row) for row in db.execute("""
        SELECT id, base_revision_id, version, updated_at, content->>'name' AS name FROM station_revision_drafts
        WHERE station_id = %s AND operator_id = %s AND submitted_revision_id IS NULL AND discarded_at IS NULL
        ORDER BY updated_at DESC, id
    """, (station_id, operator["id"]))]


@router.post("/operator/stations/{station_id}/revision-drafts", status_code=201)
def create_revision_draft(station_id: UUID, payload: StationRevisionDraftInput, operator: Operator, db: Db) -> StationRevisionDraftView:
    owned_station(db, operator["id"], station_id, lock=True)
    if latest_revision_id(db, "station", station_id) != payload.base_revision_id:
        raise HTTPException(409, "The station has a newer revision. Reload the station before saving a draft.")
    row = db.execute("""
        INSERT INTO station_revision_drafts (id, station_id, operator_id, base_revision_id, content)
        VALUES (%s, %s, %s, %s, %s) RETURNING *
    """, (uuid4(), station_id, operator["id"], payload.base_revision_id, Jsonb(revision_draft_content(payload, {})))).fetchone()
    view = revision_draft_view(db, row)
    db.commit()
    return view


@router.get("/operator/stations/{station_id}/revision-drafts/{draft_id}")
def get_revision_draft(station_id: UUID, draft_id: UUID, operator: Operator, db: Db) -> StationRevisionDraftView:
    row = owned_revision_draft(db, operator["id"], station_id, draft_id)
    if row["submitted_revision_id"] is not None:
        raise HTTPException(404, "Station change draft has already been submitted.")
    return revision_draft_view(db, row)


def check_revision_draft(row: Row, payload: StationRevisionDraftInput) -> None:
    check_version(row["version"], payload.version, submitted=row["submitted_revision_id"] is not None)
    if row["base_revision_id"] != payload.base_revision_id:
        raise HTTPException(409, "The draft is based on a different station revision. Reload the draft before continuing.")


@router.put("/operator/stations/{station_id}/revision-drafts/{draft_id}")
def save_revision_draft(station_id: UUID, draft_id: UUID, payload: StationRevisionDraftInput, operator: Operator, db: Db) -> StationRevisionDraftView:
    row = owned_revision_draft(db, operator["id"], station_id, draft_id, lock=True)
    check_revision_draft(row, payload)
    updated = db.execute("""
        UPDATE station_revision_drafts SET content = %s, version = version + 1, updated_at = now()
        WHERE id = %s RETURNING *
    """, (Jsonb(revision_draft_content(payload, row["content"])), draft_id)).fetchone()
    view = revision_draft_view(db, updated)
    db.commit()
    return view


@router.post("/operator/stations/{station_id}/revision-drafts/{draft_id}/submit", status_code=201)
def submit_revision_draft(station_id: UUID, draft_id: UUID, payload: StationRevisionDraftInput, operator: Operator, db: Db) -> SubmissionResult:
    row = owned_revision_draft(db, operator["id"], station_id, draft_id, lock=True)
    if row["submitted_revision_id"] is not None:
        return SubmissionResult(id=row["submitted_revision_id"])
    check_revision_draft(row, payload)
    station = station_input(revision_draft_content(payload, row["content"]))
    revision = submit_station_revision(db, operator["id"], station_id, station, base_revision_id=row["base_revision_id"])
    db.execute("""
        UPDATE station_revision_drafts SET content = '{}'::jsonb, submitted_revision_id = %s,
            version = version + 1, updated_at = now() WHERE id = %s
    """, (revision, draft_id))
    db.commit()
    return SubmissionResult(id=revision)


@router.delete("/operator/stations/{station_id}/revision-drafts/{draft_id}", status_code=204)
def discard_revision_draft(station_id: UUID, draft_id: UUID, operator: Operator, db: Db, version: Annotated[int, Query(ge=1)]) -> None:
    row = owned_revision_draft(db, operator["id"], station_id, draft_id, lock=True)
    check_version(row["version"], version, submitted=row["submitted_revision_id"] is not None)
    db.execute("""
        UPDATE station_revision_drafts SET content = '{}'::jsonb, discarded_at = now(), version = version + 1,
            updated_at = now() WHERE id = %s
    """, (draft_id,))
    db.commit()
