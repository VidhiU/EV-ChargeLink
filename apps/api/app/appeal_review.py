from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, ValidationError

from app.auth import Admin
from app.database import Db
from app.evidence import DocumentType, EvidenceCheck, EvidenceFile
from app.listing_checks import TechnicalCheck
from app.listings import TARGET, attach_review_evidence
from app.schemas import GalleryPhoto
from app.verification import REJECTION_SOURCE


router = APIRouter(prefix="/admin/appeals", tags=["appeal reviews"])
PAGE_SIZE = 25


class AppealPosition(BaseModel):
    id: UUID
    requested_at: AwareDatetime


class AppealQueueItem(AppealPosition):
    name: str
    operator_name: str
    target: TARGET


class AppealQueuePage(BaseModel):
    entries: list[AppealQueueItem]
    older_cursor: str | None


class AppealQueueFilters(BaseModel):
    q: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""
    cursor: str | None = Field(default=None, max_length=200)


class AppealReviewDetail(AppealQueueItem):
    revision_id: UUID
    rejected_at: AwareDatetime
    rejection_reason: str
    rejection_source: Literal["admin", "ai"]
    rejector_name: str | None
    appeal_reason: str
    status: Literal["requested", "approved", "rejected"]
    decision_reason: str | None
    decided_at: AwareDatetime | None
    reviewer_name: str | None
    details: dict[str, str]
    verification_outcome: str | None
    model_version: str | None
    confidence: int | None
    risk: str | None
    findings: list[str]
    documents: list[EvidenceFile]
    operator_documents: list[EvidenceFile]
    required_documents: list[DocumentType]
    checks: list[EvidenceCheck]
    technical_checks: list[TechnicalCheck]
    photos: list[GalleryPhoto]


APPEAL_NAME = "coalesce(sr.name, concat(coalesce(submission_station.name, 'Station'), ' · ', cr.connector_type, ' charger'))"
QUEUE_COLUMNS = f"""
    a.id, a.created_at AS requested_at, o.name AS operator_name, {APPEAL_NAME} AS name,
    CASE WHEN sr.id IS NOT NULL THEN 'station' ELSE 'charger' END AS target
"""
APPEAL_SOURCE = REJECTION_SOURCE + """
    JOIN operator_profiles o ON o.account_id = a.operator_id
    LEFT JOIN LATERAL (
        SELECT r.name FROM station_revisions r WHERE cr.id IS NOT NULL AND r.station_id = t.id
          AND r.created_at <= cr.created_at ORDER BY r.created_at DESC, r.id DESC LIMIT 1
    ) submission_station ON true
"""


@router.get("/queue")
def appeal_queue(_: Admin, db: Db, filters: Annotated[AppealQueueFilters, Query()]) -> AppealQueuePage:
    try:
        cursor = AppealPosition.model_validate_json(filters.cursor) if filters.cursor is not None else None
    except ValidationError as error:
        raise HTTPException(422, "This appeal queue page link is invalid.") from error
    rows = db.execute("SELECT " + QUEUE_COLUMNS + APPEAL_SOURCE + f"""
        WHERE d.decision = 'rejected' AND a.status = 'requested'
          AND (%(before_at)s::timestamptz IS NULL OR (a.created_at, a.id) < (%(before_at)s, %(before_id)s))
          AND (%(q)s = ''
               OR strpos(lower({APPEAL_NAME}), %(q)s) > 0 OR strpos(lower(o.name), %(q)s) > 0
               OR strpos(a.id::text, %(q)s) > 0)
        ORDER BY a.created_at DESC, a.id DESC LIMIT %(limit)s
    """, {
        "before_at": cursor.requested_at if cursor else None, "before_id": cursor.id if cursor else None,
        "q": filters.q.lower(), "limit": PAGE_SIZE + 1,
    }).fetchall()
    older = None
    if len(rows) > PAGE_SIZE:
        rows.pop()
        older = AppealPosition.model_validate(rows[-1]).model_dump_json()
    return AppealQueuePage(entries=[AppealQueueItem.model_validate(row) for row in rows], older_cursor=older)


@router.get("/{appeal_id}")
def appeal_detail(appeal_id: UUID, _: Admin, db: Db) -> AppealReviewDetail:
    row = db.execute("SELECT " + QUEUE_COLUMNS + """,
        coalesce(sr.id, cr.id) AS revision_id, d.created_at AS rejected_at, d.reason AS rejection_reason,
        d.actor_type AS rejection_source, rejector.display_name AS rejector_name,
        a.reason AS appeal_reason, a.status, a.decision_reason, a.decided_at, reviewer.display_name AS reviewer_name,
        CASE WHEN sr.id IS NOT NULL THEN jsonb_build_object('Type', sr.station_type, 'Address', sr.address,
                 'Coordinates', concat(sr.latitude, ', ', sr.longitude))
             ELSE jsonb_build_object('Connector', cr.connector_type, 'Charger', concat(cr.charger_type, ' · ', cr.power_kw, ' kW'),
                 'Hourly rate', concat('₹', to_char(cr.price_per_hour_paise / 100.0, 'FM999999990.00')))
        END AS details,
        v.id AS verification_id, v.outcome AS verification_outcome, v.model_version, v.confidence, v.risk,
        coalesce(v.findings, '[]'::jsonb) AS findings, coalesce(v.checks, '[]'::jsonb) AS checks,
        coalesce(v.technical_checks, '[]'::jsonb) AS technical_checks,
        coalesce(v.rules_snapshot->'required_documents', '[]'::jsonb) AS required_documents
    """ + APPEAL_SOURCE + """
        LEFT JOIN accounts rejector ON rejector.id = d.admin_id
        LEFT JOIN accounts reviewer ON reviewer.id = a.reviewer_id
        LEFT JOIN listing_verifications v ON v.station_revision_id = sr.id OR v.charger_revision_id = cr.id
        WHERE a.id = %s AND d.decision = 'rejected'
    """, (appeal_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Listing appeal not found.")
    evidence = {"id": row["revision_id"], "verification_id": row["verification_id"], "target": row["target"]}
    attach_review_evidence(db, [evidence])
    return AppealReviewDetail(**row, documents=evidence["documents"],
                              operator_documents=evidence["operator_documents"], photos=evidence["photos"])
