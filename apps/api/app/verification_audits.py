from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, ValidationError

from app.auth import Admin
from app.database import Db
from app.evidence import DocumentType, EvidenceCheck, EvidenceFile
from app.events import audit
from app.listing_checks import TechnicalCheck
from app.listings import TARGET, attach_review_evidence
from app.operations import Remark
from app.schemas import GalleryPhoto
from app.verification import revoke_published_approval


router = APIRouter(prefix="/admin/verification/samples", tags=["verification audits"])
AuditOutcome = Literal["reviewed", "revoked"]
PAGE_SIZE = 25


class SamplePosition(BaseModel):
    id: UUID
    completed_at: AwareDatetime


class VerificationSample(SamplePosition):
    revision_id: UUID
    target: TARGET
    name: str
    operator_name: str
    audit_outcome: AuditOutcome | None


class VerificationSamplePage(BaseModel):
    samples: list[VerificationSample]
    older_cursor: str | None


class VerificationSampleDetail(VerificationSample):
    can_revoke: bool
    model_version: str
    confidence: int | None
    risk: str | None
    findings: list[str]
    checks: list[EvidenceCheck]
    technical_checks: list[TechnicalCheck]
    required_documents: list[DocumentType]
    documents: list[EvidenceFile]
    operator_documents: list[EvidenceFile]
    photos: list[GalleryPhoto]
    reviewer_name: str | None
    reviewed_at: AwareDatetime | None
    audit_reason: str | None


class SampleReviewInput(BaseModel):
    action: AuditOutcome
    reason: Remark


SAMPLE_COLUMNS = """
    v.id, v.completed_at, coalesce(sr.id, cr.id) AS revision_id, o.name AS operator_name,
    CASE WHEN sr.id IS NOT NULL THEN 'station' ELSE 'charger' END AS target,
    coalesce(sr.name, concat(coalesce(station_name.name, 'Station'), ' · ', cr.connector_type, ' charger')) AS name,
    a.outcome AS audit_outcome
"""

SAMPLE_SOURCE = """
    FROM listing_verifications v
    LEFT JOIN station_revisions sr ON sr.id = v.station_revision_id
    LEFT JOIN charger_revisions cr ON cr.id = v.charger_revision_id
    LEFT JOIN chargers c ON c.id = cr.charger_id
    JOIN stations s ON s.id = coalesce(sr.station_id, c.station_id)
    JOIN operator_profiles o ON o.account_id = s.operator_id
    LEFT JOIN LATERAL (
        SELECT r.name FROM station_revisions r WHERE cr.id IS NOT NULL AND r.station_id = s.id
          AND r.created_at <= v.created_at ORDER BY r.created_at DESC, r.id DESC LIMIT 1
    ) station_name ON true
    LEFT JOIN listing_verification_audits a ON a.verification_id = v.id
    LEFT JOIN accounts reviewer ON reviewer.id = a.reviewer_id
    WHERE v.sampled AND v.completed_at IS NOT NULL
"""


@router.get("")
def verification_samples(_: Admin, db: Db, status: Literal["pending", "completed"] = "pending",
                         cursor: Annotated[str | None, Query(max_length=200)] = None) -> VerificationSamplePage:
    try:
        position = SamplePosition.model_validate_json(cursor) if cursor is not None else None
    except ValidationError as error:
        raise HTTPException(422, "This sampled approval page link is invalid.") from error
    rows = db.execute("SELECT " + SAMPLE_COLUMNS + SAMPLE_SOURCE + """
        AND (a.verification_id IS NOT NULL) = %(completed)s
        AND (%(before_at)s::timestamptz IS NULL OR (v.completed_at, v.id) < (%(before_at)s, %(before_id)s))
        ORDER BY v.completed_at DESC, v.id DESC LIMIT %(limit)s
    """, {
        "completed": status == "completed",
        "before_at": position.completed_at if position else None,
        "before_id": position.id if position else None,
        "limit": PAGE_SIZE + 1,
    }).fetchall()
    older = None
    if len(rows) > PAGE_SIZE:
        rows.pop()
        older = SamplePosition.model_validate(rows[-1]).model_dump_json()
    return VerificationSamplePage(samples=[VerificationSample.model_validate(row) for row in rows], older_cursor=older)


@router.get("/{sample_id}")
def verification_sample(sample_id: UUID, _: Admin, db: Db) -> VerificationSampleDetail:
    row = db.execute("SELECT " + SAMPLE_COLUMNS + """,
        coalesce(sr.is_published, cr.is_published) AND s.availability_status <> 'closed' AS can_revoke,
        v.model_version, v.confidence, v.risk, v.findings, v.checks, v.technical_checks,
        coalesce(v.rules_snapshot->'required_documents', '[]'::jsonb) AS required_documents,
        reviewer.display_name AS reviewer_name, a.reviewed_at, a.reason AS audit_reason
    """ + SAMPLE_SOURCE + " AND v.id = %s", (sample_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Sampled approval not found.")
    evidence = {"id": row["revision_id"], "verification_id": row["id"], "target": row["target"]}
    attach_review_evidence(db, [evidence])
    return VerificationSampleDetail(**row, documents=evidence["documents"],
                                    operator_documents=evidence["operator_documents"], photos=evidence["photos"])


@router.post("/{sample_id}/review", status_code=204)
def review_verification_sample(sample_id: UUID, payload: SampleReviewInput, admin: Admin, db: Db) -> None:
    sample = db.execute("""
        SELECT station_revision_id, charger_revision_id FROM listing_verifications
        WHERE id = %s AND sampled AND completed_at IS NOT NULL FOR UPDATE
    """, (sample_id,)).fetchone()
    if sample is None:
        raise HTTPException(404, "Sampled approval not found.")
    if db.execute("SELECT 1 FROM listing_verification_audits WHERE verification_id = %s", (sample_id,)).fetchone():
        raise HTTPException(409, "This approval sample has already been reviewed.")
    revision = sample["station_revision_id"] or sample["charger_revision_id"]
    if payload.action == "revoked":
        target = "station" if sample["station_revision_id"] else "charger"
        revoke_published_approval(db, target, revision, admin["id"], payload.reason)
    db.execute("""
        INSERT INTO listing_verification_audits (verification_id, reviewer_id, outcome, reason)
        VALUES (%s, %s, %s, %s)
    """, (sample_id, admin["id"], payload.action, payload.reason))
    audit(db, "verification_sample_reviewed", revision, admin["id"], payload.reason,
          data={"verification_id": str(sample_id), "audit_outcome": payload.action})
    db.commit()
