"""Automatic, reusable checks of synthetic operator credentials."""

import logging
from time import sleep
from uuid import uuid4

import psycopg
from psycopg.types.json import Jsonb

from app import nvidia_document_review as nvidia
from app.database import Connection, connect
from app.document_comparison import SubmittedDetails
from app.document_identifiers import fingerprint_identifiers, scoped_identifier_key
from app.evidence import DOCUMENT_LABELS
from app.events import audit, notify, notify_admins


logger = logging.getLogger(__name__)


def evaluate_observation(kind: str, result: nvidia.DocumentObservation) -> tuple[str, list[str]]:
    findings = []
    if result.method != "ocr_and_text_model" or result.readability == "poor":
        findings.append("The document text was not readable enough for automatic AI verification.")
    if result.detected_type != kind:
        findings.append("AI could not identify the expected document type.")
    if result.expiry == "appears_expired":
        findings.append("AI found an expired document.")
    for field in result.field_checks:
        label = field.field.replace("_", " ").capitalize()
        if field.outcome != "match":
            findings.append(f"{label}: {field.outcome.replace('_', ' ')}.")
    identifiers = result.identifier_checks
    if kind != "property_permission" and not any(check.outcome == "format_ok" for check in identifiers):
        findings.append("A readable identifier with a valid format is required.")
    for check in identifiers:
        if check.outcome == "format_ok" or (kind == "property_permission" and check.outcome == "missing" and check.kind is None):
            continue
        findings.append(f"{(check.kind or 'Identifier').upper()}: {check.outcome.replace('_', ' ')}.")
    if findings:
        return "manual", findings
    passed = ["AI verified the expected document type."]
    passed.extend(f"{field.field.replace('_', ' ').capitalize()} matches." for field in result.field_checks)
    passed.extend(f"{check.kind.upper()} format is valid." for check in identifiers if check.kind and check.outcome == "format_ok")
    passed.append("The displayed expiry date appears current." if result.expiry == "appears_current" else "No expired date was identified.")
    return "pass", passed


def process_operator_document(db: Connection) -> bool:
    item = db.execute("""
        SELECT r.*, d.operator_id, d.document_type, d.content, d.ai_consent
        FROM operator_ai_reviews r JOIN operator_documents d ON d.id = r.document_id
        WHERE r.status = 'queued' OR (r.status = 'running' AND r.started_at < now() - interval '3 minutes')
        ORDER BY r.created_at, r.id LIMIT 1 FOR UPDATE OF r SKIP LOCKED
    """).fetchone()
    if item is None:
        return False
    attempt = uuid4()
    duplicate = db.execute("""
        SELECT EXISTS (SELECT 1 FROM operator_documents WHERE operator_id <> %s AND sha256(content) = sha256(%s::bytea)) AS found
    """, (item["operator_id"], item["content"])).fetchone()["found"]
    db.execute("""
        UPDATE operator_ai_reviews SET status='running', attempt_id=%s, started_at=now(), completed_at=NULL,
            model=%s, prompt_version=%s WHERE id=%s
    """, (attempt, nvidia.MODEL, nvidia.PROMPT_VERSION, item["id"]))
    db.commit()

    observation = None
    fingerprints = {}
    kind = item["document_type"]
    key = nvidia.api_key()
    if duplicate:
        status, findings = "manual", ["An identical operator document was uploaded by another operator. Manual review is required."]
    elif not item["ai_consent"] or not key:
        status, findings = "error", ["Automatic NVIDIA verification is unavailable. Manual review is required."]
    else:
        try:
            content, pages = nvidia.prepare_document(item["content"])
            submitted = SubmittedDetails(business_name=item["subject_name"] if kind == "business_registration" else None,
                                         contact_name=item["subject_name"] if kind != "business_registration" else None,
                                         station_address=item["station_address"] or None)
            result, valid_numbers = nvidia.review_document(content, pages, key, kind, submitted)
            observation = result.model_dump(mode="json")
            status, findings = evaluate_observation(kind, result)
            if status == "pass" and kind in ("identity_proof", "property_permission"):
                fingerprints = fingerprint_identifiers(scoped_identifier_key(item["operator_id"]), valid_numbers)
        except nvidia.InvalidDocumentError:
            status, findings = "manual", ["The sample is not a readable supported image or PDF."]
        except nvidia.DocumentReviewError as error:
            status, findings = "error", [f"AI verification could not complete ({error.code.replace('_', ' ')}). Manual review is required."]

    saved = db.execute("""
        UPDATE operator_ai_reviews SET status=%s, observation=%s, findings=%s, identifier_fingerprints=%s, completed_at=now()
        WHERE id=%s AND attempt_id=%s RETURNING id
    """, (status, Jsonb(observation) if observation else None, Jsonb(findings), Jsonb(fingerprints), item["id"], attempt)).fetchone()
    if saved:
        audit(db, "operator_document_ai_review_finished", item["document_id"], reason=findings[0], automated=True,
              data={"status": status, "findings": findings, "model": nvidia.MODEL, "prompt_version": nvidia.PROMPT_VERSION,
                    "observation": observation})
        label = DOCUMENT_LABELS[kind]
        message = f"{label}: AI verification passed." if status == "pass" else f"{label}: manual review is required."
        notify(db, item["operator_id"], f"operator-document-review:{item['id']}", message, "/operator/documents")
        if status != "pass":
            notify_admins(db, f"operator-document-review:{item['id']}", f"{label} needs manual verification.",
                          f"/admin/accounts/{item['operator_id']}")
    db.commit()
    return True


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    logger.info("Operator document verification worker started.")
    while True:
        try:
            with connect() as connection:
                worked = process_operator_document(connection)
        except psycopg.Error:
            logger.exception("Operator document verification worker will retry.")
            worked = False
        sleep(1 if worked else 5)
