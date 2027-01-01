from datetime import UTC, datetime, time, timedelta
from hashlib import sha256
from os import getenv
from re import fullmatch
from secrets import randbelow
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, model_validator

from app.auth import Admin, Operator
from app.bookings import IST
from app.database import Connection, Db, Row
from app.document_identifiers import compare_identity_evidence
from app.evidence import COMPANY_DOCUMENTS, DOCUMENT_LABELS, HOST_DOCUMENTS, CompanyDocument, EvidenceCheck, HostDocument
from app.events import audit, notify, notify_admins
from app.listing_checks import evaluate_technical_checks
from app.listings import TARGET, apply_listing_decision
from app.operations import BOOKING_OWNER, Remark, cancel_booking
from app.schemas import VerificationActivity, VerificationError, VerificationOverview

router = APIRouter(tags=["verification"])


class VerificationRules(BaseModel):
    auto_decisions: bool
    approve_threshold: int = Field(ge=1, le=100)
    reject_threshold: int = Field(ge=0, le=99)
    audit_percent: int = Field(ge=0, le=100)
    prior_approvals: int = Field(ge=1, le=100)
    max_auto_chargers: int = Field(default=3, ge=1, le=10)
    operator_explanation_detail: Literal["summary", "detailed"] = "summary"
    required_authorized_documents: list[CompanyDocument] = Field(default_factory=lambda: list(COMPANY_DOCUMENTS), max_length=2)
    required_private_documents: list[HostDocument] = Field(default_factory=lambda: list(HOST_DOCUMENTS), max_length=3)

    @model_validator(mode="after")
    def ordered_thresholds(self):
        if self.reject_threshold >= self.approve_threshold:
            raise ValueError("The rejection threshold must be lower than the approval threshold.")
        for documents in (self.required_authorized_documents, self.required_private_documents):
            if len(set(documents)) != len(documents):
                raise ValueError("A document type can only be required once.")
        return self


class AppealInput(BaseModel):
    reason: Remark


class AppealDecision(BaseModel):
    decision: Literal["approved", "rejected"]
    reason: Remark


VERIFICATION_SOURCE = """
    SELECT v.*, coalesce(sr.id, cr.id) AS revision_id, t.id AS station_id, t.operator_id,
           coalesce(sr.approval_status, cr.approval_status) AS approval_status,
           (SELECT count(DISTINCT st.id) FROM stations st JOIN station_revisions revisions ON revisions.station_id = st.id
            WHERE st.operator_id = t.operator_id AND revisions.approval_status = 'approved') AS prior_approvals
    FROM listing_verifications v
    LEFT JOIN station_revisions sr ON sr.id = v.station_revision_id
    LEFT JOIN charger_revisions cr ON cr.id = v.charger_revision_id
    LEFT JOIN chargers c ON c.id = cr.charger_id
    JOIN stations t ON t.id = coalesce(sr.station_id, c.station_id)
"""


def evaluate_fixture(proof: bytes | None) -> tuple[str, int | None, str, str]:
    if getenv("APP_ENV") != "development":
        return "error", None, "medium", "A live document verifier has not been configured."
    fixture = fullmatch(rb"CHARGELINK DEMO: (PASS|FAIL)(?:\r?\n[A-Za-z0-9_-]{1,80})?(?:\r?\n)?", proof or b"")
    if fixture and fixture.group(1) == b"PASS":
        return "pass", 99, "low", "Synthetic pass fixture recognized."
    if fixture and fixture.group(1) == b"FAIL":
        return "fail", 5, "high", "Synthetic mismatch fixture recognized."
    return "manual", None, "medium", "This submission needs manual document review."


def evaluate_evidence(db: Connection, item: Row, profile_reviews: dict | None = None) -> tuple[list[EvidenceCheck], bool]:
    files = db.execute("""
        SELECT id, document_type, content, 'listing' AS source FROM submission_proofs
        WHERE station_revision_id = %s OR charger_revision_id = %s
        UNION ALL
        SELECT d.id, d.document_type, d.content, 'profile' FROM verification_operator_documents assignment
        JOIN operator_documents d ON d.id = assignment.document_id WHERE assignment.verification_id = %s
        ORDER BY document_type, id
    """, (item["revision_id"], item["revision_id"], item["id"])).fetchall()
    hashes = [sha256(file["content"]).digest() for file in files]
    duplicates = set()
    if hashes:
        duplicates = {row["content_hash"] for row in db.execute("""
            SELECT sha256(p.content) AS content_hash FROM submission_proofs p
            LEFT JOIN station_revisions sr ON sr.id = p.station_revision_id
            LEFT JOIN charger_revisions cr ON cr.id = p.charger_revision_id
            LEFT JOIN chargers c ON c.id = cr.charger_id JOIN stations s ON s.id = coalesce(sr.station_id, c.station_id)
            WHERE s.operator_id <> %s AND sha256(p.content) = ANY(%s)
            UNION
            SELECT sha256(content) FROM operator_documents WHERE operator_id <> %s AND sha256(content) = ANY(%s)
        """, (item["operator_id"], hashes, item["operator_id"], hashes))}
    # Reused photographs also need review across different listings owned by the
    # same operator. A revision of the same station or charger may reuse its evidence.
    if profile_reviews is not None:
        repeated_photos = {row["content_hash"] for row in db.execute("""
            SELECT DISTINCT sha256(p.content) AS content_hash FROM submission_proofs p
            JOIN submission_proofs other ON sha256(other.content)=sha256(p.content) AND other.id<>p.id
            LEFT JOIN station_revisions sr ON sr.id=p.station_revision_id
            LEFT JOIN station_revisions sr2 ON sr2.id=other.station_revision_id
            LEFT JOIN charger_revisions cr ON cr.id=p.charger_revision_id
            LEFT JOIN charger_revisions cr2 ON cr2.id=other.charger_revision_id
            WHERE (p.station_revision_id=%s OR p.charger_revision_id=%s)
              AND p.document_type IN ('setup_photo','installation_photo','charger_photo')
              AND other.document_type IN ('setup_photo','installation_photo','charger_photo')
              AND (sr.station_id IS DISTINCT FROM sr2.station_id OR cr.charger_id IS DISTINCT FROM cr2.charger_id)
        """, (item["revision_id"], item["revision_id"])).fetchall()}
        duplicates.update(repeated_photos)
    checks = []
    for file, digest in zip(files, hashes):
        if profile_reviews is None:
            outcome, confidence, risk, explanation = evaluate_fixture(file["content"])
        else:
            review = profile_reviews.get(file["id"])
            if review:
                outcome, confidence = review["status"], None
                risk = "low" if outcome == "pass" else "medium"
                explanation = " ".join(review["findings"])
            elif file["document_type"] in (item["rules_snapshot"] or {}).get("required_documents", []):
                outcome, confidence, risk, explanation = "manual", None, "medium", "Operator AI verification is missing."
            else:
                outcome, confidence, risk, explanation = "pass", None, "low", "No exact duplicate detected. AI document review is not required for this evidence."
        if digest in duplicates:
            outcome, confidence, risk, explanation = "duplicate", None, "high", "A matching proof was uploaded for another operator or listing. Manual review is required." if profile_reviews is not None else "A matching proof belongs to another operator. Manual review is required."
        checks.append(EvidenceCheck(document_id=file["id"], document_type=file["document_type"], source=file["source"],
                                    outcome=outcome, confidence=confidence, risk=risk, explanation=explanation))
    required = (item["rules_snapshot"] or {}).get("required_documents", [])
    provided = {file["document_type"] for file in files}
    for document_type in required:
        if document_type not in provided:
            source = "profile" if document_type in (*COMPANY_DOCUMENTS, *HOST_DOCUMENTS) else "listing"
            checks.append(EvidenceCheck(document_id=None, document_type=document_type, source=source, outcome="missing",
                                        confidence=None, risk="medium", explanation="Required document was missing at submission."))
    return checks, bool(duplicates)


def summarize_checks(checks: list[EvidenceCheck]) -> tuple[str, int | None, str, str]:
    if getenv("APP_ENV") != "development":
        return "error", None, "medium", "A live document verifier has not been configured."
    outcomes = {check.outcome for check in checks}
    if "duplicate" in outcomes:
        return "manual", None, "high", "Matching evidence requires manual review."
    if "missing" in outcomes:
        return "manual", None, "medium", "Required documents are missing."
    if "fail" in outcomes:
        return "fail", 5, "high", "Synthetic mismatch fixture recognized."
    if outcomes == {"pass"}:
        return "pass", 99, "low", "All submitted evidence passed the synthetic checks."
    return "manual", None, "medium", "This submission needs manual document review."


def run_verification(db: Connection) -> None:
    item = db.execute(VERIFICATION_SOURCE + """
        WHERE v.outcome = 'pending' AND NOT EXISTS (
            SELECT 1 FROM verification_operator_ai_reviews m JOIN operator_ai_reviews r ON r.id=m.review_id
            WHERE m.verification_id=v.id AND r.status IN ('queued','running'))
        ORDER BY v.created_at LIMIT 1 FOR UPDATE OF v SKIP LOCKED
    """).fetchone()
    if not item:
        return
    rules = item["rules_snapshot"] or db.execute("SELECT * FROM verification_settings WHERE id").fetchone()
    automatic = rules.get("verification_mode") == "operator_ai"
    profile_reviews = {row["document_id"]: row for row in db.execute("""
        SELECT r.document_id, r.status, r.findings, r.identifier_fingerprints, d.document_type
        FROM verification_operator_ai_reviews m JOIN operator_ai_reviews r ON r.id=m.review_id
        JOIN operator_documents d ON d.id=r.document_id WHERE m.verification_id=%s
    """, (item["id"],)).fetchall()} if automatic else None
    if profile_reviews:
        private = {row["document_type"]: row for row in profile_reviews.values() if row["status"] == "pass"}
        identity, permission = private.get("identity_proof"), private.get("property_permission")
        if identity and permission:
            subject_ids = identity["identifier_fingerprints"]
            property_ids = permission["identifier_fingerprints"]
            comparisons = compare_identity_evidence(subject_ids.get("values", {}), property_ids.get("values", {}))
            if any(check.outcome == "possible_mismatch" for check in comparisons) or (comparisons and subject_ids.get("key") != property_ids.get("key")):
                for review in (identity, permission):
                    review["status"] = "manual"
                    review["findings"].append("Identity and property documents contain inconsistent or unverifiable identifiers.")
    checks, duplicate = evaluate_evidence(db, item, profile_reviews)
    if automatic:
        outcomes = {check.outcome for check in checks}
        if "error" in outcomes:
            outcome, risk, note = "error", "medium", "Operator AI verification could not complete. Sent for manual review."
        elif outcomes == {"pass"}:
            outcome, risk, note = "pass", "low", "The required operator documents passed AI verification."
        else:
            outcome, risk, note = "manual", "high" if duplicate else "medium", "Operator documents or duplicate evidence need manual review."
        confidence = None
    else:
        outcome, confidence, risk, note = summarize_checks(checks)
    technical_checks = evaluate_technical_checks(db, item, rules.get("technical_policy"))
    technical_flags = [check for check in technical_checks if check.outcome == "manual"]
    if technical_flags:
        if outcome != "error":
            outcome, confidence, note = "manual", None, "Listing details require manual review."
        risk = "high" if risk == "high" or any(check.risk == "high" for check in technical_flags) else "medium"
    findings = [note]
    findings.extend(f"{DOCUMENT_LABELS[check.document_type]}: {check.explanation}" for check in checks)
    findings.extend(check.explanation for check in technical_flags)
    prior_approvals = rules.get("prior_approval_count", item["prior_approvals"])
    batch_size = rules.get("batch_charger_count", 1)
    batch_limit = rules.get("max_auto_chargers", 1)
    if not automatic and rules.get("gallery_review_required"):
        findings.append("Gallery photo changes require manual review of image content and location privacy.")
    if not automatic and prior_approvals < rules["prior_approvals"]:
        findings.append("This operator has not reached the minimum prior approvals.")
    if not automatic and batch_size > batch_limit:
        findings.append(f"This submission contains {batch_size} chargers, above the automatic decision limit of {batch_limit}. Manual review is required.")
    eligible = (rules["auto_decisions"] and not duplicate and not technical_flags
                and item["approval_status"] in ("submitted", "resubmitted")
                and (automatic or (not rules.get("gallery_review_required")
                    and prior_approvals >= rules["prior_approvals"] and batch_size <= batch_limit)))
    decision = None
    if automatic and eligible and outcome == "pass":
        decision = "approve"
        note = "Required operator documents passed AI verification and listing checks passed."
        findings[0] = note
    elif automatic and outcome == "pass" and not rules["auto_decisions"]:
        findings.append("Automatic publication is disabled by the administrator. Sent for manual review.")
    elif not automatic and eligible and confidence is not None:
        if outcome == "pass" and confidence >= rules["approve_threshold"]:
            decision = "approve"
        if outcome == "fail" and confidence <= rules["reject_threshold"]:
            decision = "reject"
    sampled = decision == "approve" and randbelow(100) < rules["audit_percent"]
    db.execute("""
        UPDATE listing_verifications SET outcome=%s, confidence=%s, risk=%s, findings=%s, checks=%s, technical_checks=%s, sampled=%s,
            completed_at=now() WHERE id=%s
    """, (outcome, confidence, risk, Jsonb(findings), Jsonb([check.model_dump(mode="json") for check in checks]),
          Jsonb([check.model_dump(mode="json") for check in technical_checks]), sampled, item["id"]))
    extra = dict(model=item["model_version"], outcome=outcome, confidence=confidence, risk=risk, findings=findings, sampled=sampled,
                 checks=[check.model_dump(mode="json") for check in checks],
                 technical_checks=[check.model_dump(mode="json") for check in technical_checks], rules=rules)
    if decision:
        try:
            apply_listing_decision(db, "station" if item["station_revision_id"] else "charger", item["revision_id"],
                                   decision, note, None, verification=extra)
        except HTTPException as exc:
            if exc.status_code != 409:
                raise
            decision = None
            sampled = False
            extra["sampled"] = False
            db.execute("UPDATE listing_verifications SET sampled = false WHERE id = %s", (item["id"],))
    audit(db, "verification_finished", item["revision_id"], reason=note, data=extra, automated=True)
    if sampled:
        notify_admins(db, f"verification:sample:{item['id']}", "An automatic approval is ready for audit.",
                      f"/admin/verification/samples/{item['id']}")
    if not decision:
        message = "Verification could not be completed. Review the listing manually." if outcome == "error" else "A listing is ready for manual review."
        notify_admins(db, f"verification:manual:{item['id']}", message, "/admin/reviews")
        notify(db, item["operator_id"], f"verification:manual:{item['id']}", "Your listing has been sent for manual review.",
               f"/operator/stations/{item['station_id']}?view=evidence")


ADMIN_VERIFICATION_ROWS = """
        SELECT v.id, v.station_revision_id, v.charger_revision_id, coalesce(sr.name, sr2.name) AS station_name,
               CASE WHEN v.station_revision_id IS NOT NULL THEN 'station' ELSE 'charger' END AS target,
               v.outcome, v.confidence, v.risk, v.findings, v.model_version, v.sampled, v.completed_at, v.checks, v.technical_checks
        FROM listing_verifications v LEFT JOIN station_revisions sr ON sr.id=v.station_revision_id
        LEFT JOIN charger_revisions cr ON cr.id=v.charger_revision_id LEFT JOIN chargers c ON c.id=cr.charger_id
        LEFT JOIN LATERAL (SELECT name FROM station_revisions WHERE station_id=c.station_id
            ORDER BY created_at DESC,id DESC LIMIT 1) sr2 ON true
"""


@router.get("/admin/verification")
def verification_results(_: Admin, db: Db) -> list[dict]:
    return db.execute(ADMIN_VERIFICATION_ROWS + """
        ORDER BY v.created_at DESC LIMIT 100
    """).fetchall()


def verification_overview(db: Connection) -> VerificationOverview:
    now = datetime.now(UTC)
    today = datetime.combine(now.astimezone(IST).date(), time.min, IST)
    window_start = today - timedelta(days=29)
    rows = db.execute("""
        WITH runs AS (
            SELECT v.completed_at, v.created_at, v.outcome,
                   (SELECT d.decision FROM approval_decisions d
                    WHERE d.actor_type = 'ai' AND d.decision IN ('approved', 'rejected')
                      AND (d.station_revision_id = v.station_revision_id OR d.charger_revision_id = v.charger_revision_id)
                    ORDER BY d.created_at, d.id LIMIT 1) AS decision
            FROM listing_verifications v
            WHERE v.completed_at BETWEEN %(window_start)s AND %(now)s AND v.outcome <> 'pending'
        )
        SELECT period.label,
               count(*) FILTER (WHERE runs.decision = 'approved') AS auto_approved,
               count(*) FILTER (WHERE runs.decision = 'rejected') AS auto_rejected,
               count(runs.completed_at) FILTER (WHERE runs.decision IS NULL) AS escalated,
               count(*) FILTER (WHERE runs.outcome = 'error') AS errors,
               avg(extract(epoch FROM runs.completed_at - runs.created_at)) AS average_seconds
        FROM (VALUES ('today', %(today)s), ('last_30_days', %(window_start)s)) AS period(label, starts_at)
        LEFT JOIN runs ON runs.completed_at >= period.starts_at
        GROUP BY period.label
    """, {"today": today, "window_start": window_start, "now": now})
    by_period = {row["label"]: VerificationActivity.model_validate(row) for row in rows}
    errors = db.execute(ADMIN_VERIFICATION_ROWS + """
        WHERE v.outcome = 'error' AND v.completed_at BETWEEN %s AND %s
        ORDER BY v.completed_at DESC, v.id DESC LIMIT 8
    """, (window_start, now))
    return VerificationOverview(
        today=by_period["today"], last_30_days=by_period["last_30_days"],
        recent_errors=[VerificationError.model_validate(row) for row in errors],
    )


@router.get("/admin/verification/settings")
def verification_settings(_: Admin, db: Db) -> VerificationRules:
    return VerificationRules.model_validate(db.execute("SELECT * FROM verification_settings WHERE id").fetchone())


@router.put("/admin/verification/settings")
def update_verification_settings(payload: VerificationRules, admin: Admin, db: Db) -> VerificationRules:
    values = payload.model_dump()
    for key in ("required_authorized_documents", "required_private_documents", "max_auto_chargers", "operator_explanation_detail"):
        if key not in payload.model_fields_set:
            values[key] = None
    row = db.execute("""
        UPDATE verification_settings SET auto_decisions=%(auto_decisions)s, approve_threshold=%(approve_threshold)s,
        reject_threshold=%(reject_threshold)s, audit_percent=%(audit_percent)s, prior_approvals=%(prior_approvals)s,
        max_auto_chargers=coalesce(%(max_auto_chargers)s, max_auto_chargers),
        operator_explanation_detail=coalesce(%(operator_explanation_detail)s, operator_explanation_detail),
        required_authorized_documents=coalesce(%(required_authorized_documents)s::text[], required_authorized_documents),
        required_private_documents=coalesce(%(required_private_documents)s::text[], required_private_documents)
        WHERE id RETURNING *
    """, values).fetchone()
    updated = VerificationRules.model_validate(row)
    audit(db, "verification_settings_updated", None, admin["id"], data=updated.model_dump())
    db.commit()
    return updated


REJECTION_SOURCE = """
    FROM approval_decisions d LEFT JOIN station_revisions sr ON sr.id=d.station_revision_id
    LEFT JOIN charger_revisions cr ON cr.id=d.charger_revision_id LEFT JOIN chargers c ON c.id=cr.charger_id
    JOIN stations t ON t.id=coalesce(sr.station_id,c.station_id)
    LEFT JOIN listing_appeals a ON a.decision_id=d.id
"""

REJECTIONS = """
    SELECT d.id, d.reason, d.created_at, d.station_revision_id, d.charger_revision_id,
           coalesce(sr.name, concat(cr.connector_type,' charger')) AS name,
           CASE WHEN t.archived_at IS NOT NULL OR c.archived_at IS NOT NULL THEN 'archived'
                ELSE coalesce(sr.approval_status, cr.approval_status) END AS current_status, t.operator_id,
           t.id AS station_id, c.id AS charger_id, a.status AS appeal_status, a.id AS appeal_id,
           a.reason AS appeal_reason, a.decision_reason
""" + REJECTION_SOURCE + " WHERE d.decision='rejected'"

LATEST_REJECTION = """
    AND NOT EXISTS (SELECT 1 FROM approval_decisions recent WHERE recent.decision = 'rejected'
        AND (recent.station_revision_id = d.station_revision_id OR recent.charger_revision_id = d.charger_revision_id)
        AND (recent.created_at, recent.id) > (d.created_at, d.id))
"""


@router.get("/operator/appeals")
def operator_appeals(operator: Operator, db: Db) -> list[dict]:
    return db.execute(REJECTIONS + " AND t.operator_id=%s " + LATEST_REJECTION +
                      " ORDER BY d.created_at DESC LIMIT 100", (operator["id"],)).fetchall()


@router.post("/operator/appeals/{decision_id}", status_code=201)
def request_appeal(decision_id: UUID, payload: AppealInput, operator: Operator, db: Db) -> dict:
    decision = db.execute(REJECTIONS + " AND d.id=%s AND t.operator_id=%s " + LATEST_REJECTION,
                          (decision_id, operator["id"])).fetchone()
    if decision is None or decision["current_status"] != "rejected":
        raise HTTPException(409, "Only the latest rejection can be appealed.")
    table = ("SELECT id FROM stations WHERE id=%s AND archived_at IS NULL FOR UPDATE" if decision["station_revision_id"]
             else "SELECT id FROM chargers WHERE id=%s AND archived_at IS NULL FOR UPDATE")
    if not db.execute(table, (decision["station_id"] if decision["station_revision_id"] else decision["charger_id"],)).fetchone():
        raise HTTPException(409, "Archived listings cannot be appealed.")
    newer = db.execute("""
        SELECT 1 FROM station_revisions x JOIN station_revisions y ON x.station_id=y.station_id
        WHERE y.id=%s AND (x.created_at,x.id)>(y.created_at,y.id)
        UNION ALL
        SELECT 1 FROM charger_revisions x JOIN charger_revisions y ON x.charger_id=y.charger_id
        WHERE y.id=%s AND (x.created_at,x.id)>(y.created_at,y.id)
    """, (decision["station_revision_id"], decision["charger_revision_id"])).fetchone()
    if newer:
        raise HTTPException(409, "Review the newer submission for this listing.")
    appeal = uuid4()
    row = db.execute("""
        INSERT INTO listing_appeals (id,decision_id,operator_id,reason) VALUES (%s,%s,%s,%s)
        ON CONFLICT (decision_id) DO NOTHING RETURNING id
    """, (appeal, decision_id, operator["id"], payload.reason)).fetchone()
    if not row:
        raise HTTPException(409, "This rejection already has an appeal.")
    audit(db, "listing_appeal_requested", appeal, operator["id"], payload.reason)
    notify_admins(db, f"appeal:{appeal}", "An operator requested a manual appeal.", f"/admin/reviews/appeals/{appeal}")
    db.commit()
    return {"id": str(appeal)}


@router.get("/admin/appeals")
def admin_appeals(_: Admin, db: Db) -> list[dict]:
    return db.execute(REJECTIONS + " AND a.id IS NOT NULL ORDER BY (a.status='requested') DESC,a.created_at DESC LIMIT 100").fetchall()


@router.post("/admin/appeals/{appeal_id}", status_code=204)
def decide_appeal(appeal_id: UUID, payload: AppealDecision, admin: Admin, db: Db) -> None:
    row = db.execute(REJECTIONS + " AND a.id=%s", (appeal_id,)).fetchone()
    if not row or row["appeal_status"] != "requested":
        raise HTTPException(409, "This appeal is unavailable or has already been decided.")
    if payload.decision == "approved":
        target = "station" if row["station_revision_id"] else "charger"
        apply_listing_decision(db, target, row["station_revision_id"] or row["charger_revision_id"],
                               "approve", payload.reason, admin["id"], appeal=True)
    changed = db.execute("""
        UPDATE listing_appeals SET status=%s, decision_reason=%s, reviewer_id=%s, decided_at=now()
        WHERE id=%s AND status='requested' RETURNING id
    """, (payload.decision, payload.reason, admin["id"], appeal_id)).fetchone()
    if not changed:
        raise HTTPException(409, "This appeal has already been decided.")
    audit(db, f"listing_appeal_{payload.decision}", appeal_id, admin["id"], payload.reason)
    notify(db, row["operator_id"], f"appeal:{appeal_id}:{payload.decision}",
           f"Your listing appeal was {payload.decision}. {payload.reason}", "/operator/appeals")
    db.commit()


@router.post("/admin/approvals/{target}/{revision_id}/revoke", status_code=204)
def revoke_approval(target: TARGET, revision_id: UUID, payload: AppealInput, admin: Admin, db: Db) -> None:
    revoke_published_approval(db, target, revision_id, admin["id"], payload.reason)
    db.commit()


def revoke_published_approval(db: Connection, target: TARGET, revision_id: UUID, admin_id: UUID, reason: str) -> None:
    if target == "station":
        row = db.execute("""
            SELECT s.id AS listing_id, s.id AS station_id, s.operator_id FROM stations s
            JOIN station_revisions r ON r.station_id=s.id AND r.is_published
            WHERE r.id=%s AND s.availability_status <> 'closed' FOR UPDATE OF s
        """, (revision_id,)).fetchone()
    else:
        row = db.execute("""
            SELECT c.id AS listing_id, s.id AS station_id, s.operator_id FROM chargers c
            JOIN stations s ON s.id=c.station_id JOIN charger_revisions r ON r.charger_id=c.id AND r.is_published
            WHERE r.id=%s AND s.availability_status <> 'closed' FOR UPDATE OF s,c
        """, (revision_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Published approval not found.")
    publication = ("SELECT is_published FROM station_revisions WHERE id = %s" if target == "station"
                   else "SELECT is_published FROM charger_revisions WHERE id = %s")
    # A concurrent decision may have changed the revision while we waited for the listing lock.
    if not db.execute(publication, (revision_id,)).fetchone()["is_published"]:
        raise HTTPException(404, "Published approval not found.")
    if target == "station":
        db.execute("UPDATE stations SET availability_status='suspended' WHERE id=%s", (row["listing_id"],))
        db.execute("UPDATE station_revisions SET is_published=false WHERE id=%s", (revision_id,))
    else:
        db.execute("UPDATE chargers SET availability_status='suspended' WHERE id=%s", (row["listing_id"],))
        db.execute("UPDATE charger_revisions SET is_published=false WHERE id=%s", (revision_id,))
    bookings = db.execute(BOOKING_OWNER + """
        WHERE s.id=%s AND (%s='station' OR c.id=%s) AND b.status IN ('pending_payment','confirmed') AND sl.starts_at >= now()
        ORDER BY b.id FOR UPDATE OF b
    """, (row["station_id"], target, row["listing_id"])).fetchall()
    for booking in bookings:
        if booking["status"] == "confirmed":
            cancel_booking(db, booking, admin_id, reason)
        else:
            db.execute("UPDATE bookings SET status='expired' WHERE id=%s", (booking["id"],))
    db.execute("""
        INSERT INTO approval_decisions (id,station_revision_id,charger_revision_id,actor_type,admin_id,decision,reason)
        VALUES (%s,%s,%s,'admin',%s,'revoked',%s)
    """, (uuid4(), revision_id if target == "station" else None, revision_id if target == "charger" else None,
          admin_id, reason))
    audit(db, "listing_approval_revoked", revision_id, admin_id, reason)
    notify(db, row["operator_id"], f"approval:revoked:{uuid4()}", f"Listing approval was revoked. {reason}",
           f"/operator/stations/{row['station_id']}")
