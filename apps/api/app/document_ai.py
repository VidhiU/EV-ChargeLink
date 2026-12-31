from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, StrictBool, computed_field

from app import nvidia_document_review as nvidia
from app.auth import Admin
from app.database import Connection, Db, Row
from app.events import audit
from app.evidence import Target
from app.listings import REVIEW_STATES


router = APIRouter(prefix="/admin/reviews", tags=["document AI review"])
Source = Literal["profile", "listing"]
ATTEMPT_LEASE = timedelta(minutes=2)


class DocumentReviewInput(BaseModel):
    source: Source
    document_id: UUID
    synthetic_confirmed: StrictBool


class DocumentReview(BaseModel):
    source: Source
    document_id: UUID
    model: str
    status: Literal["running", "completed", "failed"]
    observation: nvidia.DocumentObservation | None
    failure: nvidia.Failure | None
    started_at: datetime
    completed_at: datetime | None

    @computed_field
    @property
    def retryable(self) -> bool:
        return self.status == "failed" or (self.status == "running" and datetime.now(UTC) - self.started_at >= ATTEMPT_LEASE)


class DocumentReviewPage(BaseModel):
    availability: Literal["ready", "disabled", "unavailable"]
    reviews: list[DocumentReview]


def submission_verification(db: Connection, target: Target, revision_id: UUID) -> Row | None:
    return db.execute("""
        SELECT v.id, v.outcome, coalesce(sr.approval_status, cr.approval_status) AS review_status
        FROM listing_verifications v
        LEFT JOIN station_revisions sr ON sr.id = v.station_revision_id
        LEFT JOIN charger_revisions cr ON cr.id = v.charger_revision_id
        WHERE (%s = 'station' AND v.station_revision_id = %s) OR (%s = 'charger' AND v.charger_revision_id = %s)
    """, (target, revision_id, target, revision_id)).fetchone()


def attached_document(db: Connection, verification_id: UUID, payload: DocumentReviewInput) -> Row:
    if payload.source == "profile":
        row = db.execute("""
            SELECT d.content, d.document_type FROM verification_operator_documents a
            JOIN operator_documents d ON d.id = a.document_id
            WHERE a.verification_id = %s AND d.id = %s
        """, (verification_id, payload.document_id)).fetchone()
    else:
        row = db.execute("""
            SELECT p.content, p.document_type FROM listing_verifications v
            JOIN submission_proofs p ON p.station_revision_id = v.station_revision_id
                                    OR p.charger_revision_id = v.charger_revision_id
            WHERE v.id = %s AND p.id = %s
        """, (verification_id, payload.document_id)).fetchone()
    if row is None:
        raise HTTPException(404, "This file is not attached to the submitted revision.")
    return row


@router.get("/{target}/{revision_id}/document-ai")
def document_review_results(target: Target, revision_id: UUID, _: Admin, db: Db) -> DocumentReviewPage:
    verification = submission_verification(db, target, revision_id)
    if verification is None:
        return DocumentReviewPage(availability="unavailable", reviews=[])
    reviews = db.execute("""
        SELECT * FROM nvidia_document_reviews WHERE verification_id = %s ORDER BY started_at DESC, document_id
    """, (verification["id"],)).fetchall()
    return DocumentReviewPage(availability="ready" if nvidia.api_key() else "disabled",
                              reviews=[DocumentReview.model_validate(row) for row in reviews])


@router.post("/{target}/{revision_id}/document-ai")
def run_document_review(target: Target, revision_id: UUID, payload: DocumentReviewInput, admin: Admin, db: Db) -> DocumentReview:
    key = nvidia.api_key()
    if not key:
        raise HTTPException(503, "NVIDIA document review is unavailable in this environment.")
    if not payload.synthetic_confirmed:
        raise HTTPException(422, "Confirm that text extracted from this synthetic sample can be sent to NVIDIA.")
    verification = submission_verification(db, target, revision_id)
    if verification is None:
        raise HTTPException(404, "Submission verification not found.")
    if verification["review_status"] not in REVIEW_STATES or verification["outcome"] == "pending":
        raise HTTPException(409, "This submission is no longer awaiting manual review.")
    document = attached_document(db, verification["id"], payload)
    if document["document_type"] == "legacy_sample":
        raise HTTPException(422, "Choose a categorized evidence file.")
    try:
        content, pdf_pages = nvidia.prepare_document(document["content"])
    except nvidia.InvalidDocumentError as exc:
        raise HTTPException(422, str(exc)) from exc
    except nvidia.DocumentReviewError as exc:
        raise HTTPException(503, "The PDF could not be checked. Try again or open the original for manual review.") from exc

    identity = (verification["id"], payload.source, payload.document_id)
    attempt = uuid4()
    running = db.execute("""
        INSERT INTO nvidia_document_reviews AS r
            (verification_id, source, document_id, attempt_id, requested_by, model, prompt_version, status)
        VALUES (%s, %s, %s, %s, %s, %s, %s, 'running')
        ON CONFLICT (verification_id, source, document_id) DO UPDATE
        SET attempt_id = excluded.attempt_id, requested_by = excluded.requested_by, model = excluded.model,
            prompt_version = excluded.prompt_version, status = 'running', started_at = now(),
            completed_at = NULL, observation = NULL, failure = NULL
        WHERE r.status = 'failed' OR (r.status = 'running' AND r.started_at <= now() - %s)
        RETURNING attempt_id
    """, (*identity, attempt, admin["id"], nvidia.MODEL, nvidia.PROMPT_VERSION, ATTEMPT_LEASE)).fetchone()
    if running is None:
        existing = db.execute("""
            SELECT * FROM nvidia_document_reviews WHERE verification_id = %s AND source = %s AND document_id = %s
        """, identity).fetchone()
        return DocumentReview.model_validate(existing)
    context = {"source": payload.source, "document_id": str(payload.document_id), "document_type": document["document_type"],
               "attempt_id": str(attempt), "model": nvidia.MODEL, "ocr_engine": nvidia.OCR_ENGINE,
               "prompt_version": nvidia.PROMPT_VERSION}
    if pdf_pages is not None:
        context.update(pdf_pages=pdf_pages, pdf_renderer="poppler")
    audit(db, "nvidia_document_review_requested", revision_id, admin["id"], "Synthetic document review requested.", context)
    db.commit()

    observation, failure = None, None
    model = nvidia.MODEL
    try:
        result = nvidia.review_document(content, pdf_pages, key)
        observation = result.model_dump(mode="json")
        if result.method == "ocr_only":
            model = nvidia.OCR_ENGINE
    except nvidia.DocumentReviewError as exc:
        failure = exc.code
        if failure == "ocr_error":
            model = nvidia.OCR_ENGINE
        elif failure == "pdf_error":
            model = "poppler"
    status = "failed" if failure else "completed"
    saved = db.execute("""
        UPDATE nvidia_document_reviews SET status = %s, observation = %s, failure = %s, model = %s, completed_at = now()
        WHERE verification_id = %s AND source = %s AND document_id = %s AND attempt_id = %s
        RETURNING *
    """, (status, Jsonb(observation) if observation is not None else None, failure, model, *identity, attempt)).fetchone()
    if saved is None:
        raise HTTPException(409, "Another review has since started. Refresh to see the latest status.")
    audit(db, "nvidia_document_review_finished", revision_id, admin["id"],
          "AI document review completed." if observation else "AI document review failed.",
          {**context, "model": model, "outcome": status, "observation": observation, "failure": failure}, automated=True)
    db.commit()
    return DocumentReview.model_validate(saved)
