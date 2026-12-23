from datetime import datetime
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from psycopg.types.json import Jsonb

from app.auth import Operator
from app.database import Connection, Db, Row
from app.drafts import DraftChargerChange, DraftChargerChangeView, charger_input, check_draft_size, check_version, merge_item
from app.listings import SubmissionResult, latest_revision_id, lock_owned_charger, owned_station, submit_charger_revision


router = APIRouter(tags=["charger revision drafts"])
CHARGER_DRAFTS = "/operator/stations/{station_id}/chargers/{charger_id}/revision-drafts"


class ChargerRevisionDraftInput(BaseModel):
    version: int | None = Field(default=None, ge=1)
    base_revision_id: UUID
    charger: DraftChargerChange


class ChargerRevisionDraftSummary(BaseModel):
    id: UUID
    charger_id: UUID
    base_revision_id: UUID
    version: int
    updated_at: datetime


class ChargerRevisionDraftView(ChargerRevisionDraftSummary):
    charger: DraftChargerChangeView


def owned_draft(db: Connection, operator_id: UUID, station_id: UUID, charger_id: UUID, draft_id: UUID, *, lock: bool = False) -> Row:
    row = db.execute("""
        SELECT d.* FROM charger_revision_drafts d JOIN chargers c ON c.id = d.charger_id
        JOIN stations s ON s.id = c.station_id
        WHERE d.id = %s AND c.id = %s AND s.id = %s AND d.operator_id = %s AND s.operator_id = d.operator_id
          AND c.archived_at IS NULL AND s.archived_at IS NULL AND d.discarded_at IS NULL
    """ + (" FOR UPDATE OF d" if lock else ""), (draft_id, charger_id, station_id, operator_id)).fetchone()
    if row is None:
        raise HTTPException(404, "Charger change draft not found.")
    return row


def draft_content(charger: DraftChargerChange, previous: dict) -> dict:
    content = merge_item(charger, previous)
    check_draft_size(content["documents"])
    return content


def check_draft(row: Row, payload: ChargerRevisionDraftInput) -> None:
    check_version(row["version"], payload.version, submitted=row["submitted_revision_id"] is not None)
    if row["base_revision_id"] != payload.base_revision_id:
        raise HTTPException(409, "The draft is based on a different charger revision. Reload the draft before continuing.")


@router.get("/operator/stations/{station_id}/charger-revision-drafts")
def list_drafts(station_id: UUID, operator: Operator, db: Db) -> list[ChargerRevisionDraftSummary]:
    owned_station(db, operator["id"], station_id)
    return [ChargerRevisionDraftSummary.model_validate(row) for row in db.execute("""
        SELECT d.id, d.charger_id, d.base_revision_id, d.version, d.updated_at
        FROM charger_revision_drafts d JOIN chargers c ON c.id = d.charger_id
        WHERE c.station_id = %s AND c.archived_at IS NULL AND d.operator_id = %s
          AND d.submitted_revision_id IS NULL AND d.discarded_at IS NULL
        ORDER BY d.updated_at DESC, d.id
    """, (station_id, operator["id"]))]


@router.post(CHARGER_DRAFTS, status_code=201)
def create_draft(station_id: UUID, charger_id: UUID, payload: ChargerRevisionDraftInput, operator: Operator, db: Db) -> ChargerRevisionDraftView:
    lock_owned_charger(db, operator["id"], station_id, charger_id)
    if latest_revision_id(db, "charger", charger_id) != payload.base_revision_id:
        raise HTTPException(409, "The charger has a newer revision. Reload the charger before saving a draft.")
    row = db.execute("""
        INSERT INTO charger_revision_drafts (id, charger_id, operator_id, base_revision_id, content)
        VALUES (%s, %s, %s, %s, %s) RETURNING *
    """, (uuid4(), charger_id, operator["id"], payload.base_revision_id, Jsonb(draft_content(payload.charger, {})))).fetchone()
    view = ChargerRevisionDraftView(**row, charger=row["content"])
    db.commit()
    return view


@router.get(CHARGER_DRAFTS + "/{draft_id}")
def get_draft(station_id: UUID, charger_id: UUID, draft_id: UUID, operator: Operator, db: Db) -> ChargerRevisionDraftView:
    row = owned_draft(db, operator["id"], station_id, charger_id, draft_id)
    if row["submitted_revision_id"] is not None:
        raise HTTPException(404, "Charger change draft has already been submitted.")
    return ChargerRevisionDraftView(**row, charger=row["content"])


@router.put(CHARGER_DRAFTS + "/{draft_id}")
def save_draft(station_id: UUID, charger_id: UUID, draft_id: UUID, payload: ChargerRevisionDraftInput, operator: Operator, db: Db) -> ChargerRevisionDraftView:
    row = owned_draft(db, operator["id"], station_id, charger_id, draft_id, lock=True)
    check_draft(row, payload)
    updated = db.execute("""
        UPDATE charger_revision_drafts SET content = %s, version = version + 1, updated_at = now()
        WHERE id = %s RETURNING *
    """, (Jsonb(draft_content(payload.charger, row["content"])), draft_id)).fetchone()
    view = ChargerRevisionDraftView(**updated, charger=updated["content"])
    db.commit()
    return view


@router.post(CHARGER_DRAFTS + "/{draft_id}/submit", status_code=201)
def submit_draft(station_id: UUID, charger_id: UUID, draft_id: UUID, payload: ChargerRevisionDraftInput, operator: Operator, db: Db) -> SubmissionResult:
    row = owned_draft(db, operator["id"], station_id, charger_id, draft_id, lock=True)
    if row["submitted_revision_id"] is not None:
        return SubmissionResult(id=row["submitted_revision_id"])
    check_draft(row, payload)
    charger = charger_input(draft_content(payload.charger, row["content"]))
    revision = submit_charger_revision(db, operator["id"], station_id, charger_id, charger, base_revision_id=row["base_revision_id"])
    db.execute("""
        UPDATE charger_revision_drafts SET content = '{}'::jsonb, submitted_revision_id = %s,
            version = version + 1, updated_at = now() WHERE id = %s
    """, (revision, draft_id))
    db.commit()
    return SubmissionResult(id=revision)


@router.delete(CHARGER_DRAFTS + "/{draft_id}", status_code=204)
def discard_draft(station_id: UUID, charger_id: UUID, draft_id: UUID, operator: Operator, db: Db, version: Annotated[int, Query(ge=1)]) -> None:
    row = owned_draft(db, operator["id"], station_id, charger_id, draft_id, lock=True)
    check_version(row["version"], version, submitted=row["submitted_revision_id"] is not None)
    db.execute("""
        UPDATE charger_revision_drafts SET content = '{}'::jsonb, discarded_at = now(), version = version + 1,
            updated_at = now() WHERE id = %s
    """, (draft_id,))
    db.commit()
