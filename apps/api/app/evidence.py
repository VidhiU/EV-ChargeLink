from base64 import b64decode
from binascii import Error as InvalidBase64
from datetime import datetime
from os import getenv
from typing import Annotated, Literal, get_args
from urllib.parse import quote
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, StrictBool, StringConstraints

from app.auth import CurrentAccount, Operator, require_development
from app.database import Connection, Db, Row
from app.listing_checks import TECHNICAL_POLICY

router = APIRouter(tags=["verification evidence"])

CompanyDocument = Literal["business_registration", "signatory_id"]
HostDocument = Literal["identity_proof", "property_permission", "utility_bill"]
OperatorDocumentType = CompanyDocument | HostDocument
StationDocument = Literal["setup_photo", "installation_photo"]
ChargerDocument = Literal["charger_datasheet", "charger_photo"]
DocumentType = OperatorDocumentType | StationDocument | ChargerDocument | Literal["legacy_sample"]
Target = Literal["station", "charger"]
COMPANY_DOCUMENTS = get_args(CompanyDocument)
HOST_DOCUMENTS = get_args(HostDocument)
HOST_AI_DOCUMENTS = ("identity_proof", "property_permission")
STATION_DOCUMENTS = get_args(StationDocument)
CHARGER_DOCUMENTS = get_args(ChargerDocument)

DOCUMENT_LABELS = {
    "business_registration": "Business registration or license",
    "signatory_id": "Authorized signatory ID",
    "identity_proof": "Identity proof",
    "property_permission": "Property ownership or permission proof",
    "utility_bill": "Recent utility bill",
    "setup_photo": "Charging setup photo",
    "installation_photo": "Installation photo",
    "charger_datasheet": "Charger specification or datasheet",
    "charger_photo": "Charger and connector photo",
    "legacy_sample": "Uncategorized sample proof",
}


class SampleProof(BaseModel):
    filename: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    base64: str = Field(min_length=1, max_length=2_796_204)


class OperatorDocumentUpload(SampleProof):
    synthetic_confirmed: StrictBool = False


class StationProof(SampleProof):
    document_type: StationDocument


class ChargerProof(SampleProof):
    document_type: ChargerDocument


class EvidenceFile(BaseModel):
    id: UUID
    filename: str
    document_type: DocumentType
    created_at: datetime


class OperatorDocumentRecord(EvidenceFile):
    is_current: bool
    verification_outcome: str | None
    checked_at: datetime | None
    ai_status: str | None = None
    ai_findings: list[str] = Field(default_factory=list)


class DocumentPolicy(BaseModel):
    allowed_documents: list[OperatorDocumentType]
    required_documents: list[OperatorDocumentType]
    station_documents: list[StationDocument] = Field(default_factory=lambda: list(STATION_DOCUMENTS))
    charger_documents: list[ChargerDocument] = Field(default_factory=lambda: list(CHARGER_DOCUMENTS))


class OperatorDocuments(BaseModel):
    policy: DocumentPolicy
    documents: list[OperatorDocumentRecord]
    automatic_verification: bool = True


class EvidenceCheck(BaseModel):
    document_id: UUID | None
    document_type: DocumentType
    source: Literal["profile", "listing"]
    outcome: Literal["pass", "fail", "manual", "error", "missing", "duplicate"]
    confidence: int | None
    risk: Literal["low", "medium", "high"]
    explanation: str


def decode_proof(proof: SampleProof) -> bytes:
    try:
        content = b64decode(proof.base64, validate=True)
    except InvalidBase64 as exc:
        raise HTTPException(422, "The sample file is invalid.") from exc
    if not 0 < len(content) <= 2 * 1024 * 1024:
        raise HTTPException(422, "Sample files must be between 1 byte and 2 MB.")
    return content


def allowed_operator_documents(operator_type: str) -> tuple:
    return COMPANY_DOCUMENTS if operator_type == "authorized" else HOST_DOCUMENTS


def automatic_operator_verification() -> bool:
    # The previous fixture engine is retained for isolated legacy regression tests.
    return not (getenv("APP_ENV") == "development" and getenv("OPERATOR_DOCUMENT_VERIFICATION") == "fixture")


def required_ai_documents(operator_type: str) -> tuple:
    return COMPANY_DOCUMENTS if operator_type == "authorized" else HOST_AI_DOCUMENTS


def document_policy(operator_type: str, rules: Row) -> DocumentPolicy:
    if automatic_operator_verification():
        return DocumentPolicy(allowed_documents=list(allowed_operator_documents(operator_type)),
                              required_documents=list(required_ai_documents(operator_type)),
                              station_documents=[], charger_documents=[])
    required = rules["required_authorized_documents" if operator_type == "authorized" else "required_private_documents"]
    return DocumentPolicy(allowed_documents=list(allowed_operator_documents(operator_type)), required_documents=required)


def operator_documents(db: Connection, operator_id: UUID) -> OperatorDocuments:
    profile = db.execute("""
        SELECT o.operator_type, o.name AS business_name, a.display_name AS contact_name
        FROM operator_profiles o JOIN accounts a ON a.id = o.account_id WHERE o.account_id = %s
    """, (operator_id,)).fetchone()
    if profile is None:
        raise HTTPException(404, "Operator profile not found.")
    policy = document_policy(profile["operator_type"], db.execute("SELECT * FROM verification_settings WHERE id").fetchone())
    documents = db.execute("""
        SELECT d.id, d.document_type, d.filename, d.is_current, d.created_at,
               result.verification_outcome, coalesce(ai.completed_at, result.checked_at) AS checked_at,
               CASE WHEN ai.status IS NOT NULL THEN ai.status
                    WHEN NOT d.ai_consent THEN 'consent_required'
                    WHEN d.document_type = 'property_permission' THEN 'awaiting_station'
                    ELSE 'queued' END AS ai_status,
               coalesce(ai.findings, '[]'::jsonb) AS ai_findings
        FROM operator_documents d LEFT JOIN LATERAL (
            SELECT check_item->>'outcome' AS verification_outcome, v.completed_at AS checked_at
            FROM verification_operator_documents assignment JOIN listing_verifications v ON v.id = assignment.verification_id
            CROSS JOIN LATERAL jsonb_array_elements(v.checks) AS check_item
            WHERE assignment.document_id = d.id AND check_item->>'document_id' = d.id::text
            ORDER BY v.completed_at DESC, v.id DESC LIMIT 1
        ) result ON true LEFT JOIN LATERAL (
            SELECT status, findings, completed_at FROM operator_ai_reviews ai
            WHERE ai.document_id = d.id AND (NOT d.is_current OR ai.subject_name =
                CASE WHEN d.document_type = 'business_registration' THEN %s ELSE %s END)
            ORDER BY ai.created_at DESC, ai.id DESC LIMIT 1
        ) ai ON true
        WHERE d.operator_id = %s ORDER BY d.is_current DESC, d.created_at DESC, d.id DESC
    """, (profile["business_name"], profile["contact_name"], operator_id)).fetchall()
    if automatic_operator_verification():
        for document in documents:
            if document["document_type"] not in policy.required_documents:
                document["ai_status"] = None
                document["ai_findings"] = []
    return OperatorDocuments(policy=policy, documents=documents, automatic_verification=automatic_operator_verification())


@router.get("/operator/documents")
def get_operator_documents(operator: Operator, db: Db) -> OperatorDocuments:
    return operator_documents(db, operator["id"])


def queue_operator_review(db: Connection, document: Row, business_name: str, contact_name: str,
                          station_address: str = "") -> UUID | None:
    kind = document["document_type"]
    if not document["ai_consent"] or (kind == "property_permission" and not station_address):
        return None
    subject = business_name if kind == "business_registration" else contact_name
    address = station_address if kind == "property_permission" else ""
    db.execute("""
        INSERT INTO operator_ai_reviews (id, document_id, subject_name, station_address)
        VALUES (%s,%s,%s,%s) ON CONFLICT (document_id, subject_name, station_address) DO NOTHING
    """, (uuid4(), document["id"], subject, address))
    return db.execute("""
        SELECT id FROM operator_ai_reviews WHERE document_id = %s AND subject_name = %s AND station_address = %s
    """, (document["id"], subject, address)).fetchone()["id"]


def queue_current_operator_reviews(db: Connection, operator_id: UUID) -> None:
    if not automatic_operator_verification():
        return
    profile = db.execute("""
        SELECT o.operator_type, o.name AS business_name, a.display_name AS contact_name
        FROM operator_profiles o JOIN accounts a ON a.id = o.account_id WHERE o.account_id = %s
    """, (operator_id,)).fetchone()
    for document in db.execute("""
        SELECT id, document_type, ai_consent FROM operator_documents
        WHERE operator_id = %s AND is_current AND document_type = ANY(%s)
    """, (operator_id, list(required_ai_documents(profile["operator_type"])))).fetchall():
        queue_operator_review(db, document, profile["business_name"], profile["contact_name"])


@router.post("/operator/documents/{document_type}", status_code=201)
def upload_operator_document(document_type: OperatorDocumentType, payload: OperatorDocumentUpload, operator: Operator, db: Db) -> EvidenceFile:
    require_development()
    profile = db.execute("SELECT operator_type FROM operator_profiles WHERE account_id = %s FOR UPDATE", (operator["id"],)).fetchone()
    if profile is None:
        raise HTTPException(404, "Operator profile not found.")
    if document_type not in allowed_operator_documents(profile["operator_type"]):
        raise HTTPException(422, "Select a document type for your operator account.")
    if automatic_operator_verification() and document_type in required_ai_documents(profile["operator_type"]) and not payload.synthetic_confirmed:
        raise HTTPException(422, "Confirm the document is a synthetic sample for automatic AI review.")
    content = decode_proof(payload)
    db.execute("UPDATE operator_documents SET is_current = false WHERE operator_id = %s AND document_type = %s AND is_current",
               (operator["id"], document_type))
    row = db.execute("""
        INSERT INTO operator_documents (id, operator_id, document_type, filename, content, ai_consent)
        VALUES (%s,%s,%s,%s,%s,%s) RETURNING id, document_type, filename, created_at
    """, (uuid4(), operator["id"], document_type, payload.filename, content, payload.synthetic_confirmed)).fetchone()
    queue_current_operator_reviews(db, operator["id"])
    db.commit()
    return EvidenceFile.model_validate(row)


def private_download(proof: Row) -> Response:
    return Response(proof["content"], media_type="application/octet-stream", headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(proof['filename'], safe='')}",
        "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store",
    })


@router.get("/operator-documents/{document_id}", response_class=Response)
def download_operator_document(document_id: UUID, account: CurrentAccount, db: Db) -> Response:
    document = db.execute("""
        SELECT filename, content FROM operator_documents
        WHERE id = %s AND (%s = 'admin' OR (%s = 'operator' AND operator_id = %s))
    """, (document_id, account["role"], account["role"], account["id"])).fetchone()
    if document is None:
        raise HTTPException(404, "Document not found.")
    return private_download(document)


def capture_verifications(db: Connection, operator_id: UUID, station_id: UUID, revisions: list[tuple[Target, UUID]], *,
                          gallery_review_required: bool = False) -> None:
    account = db.execute("SELECT display_name FROM accounts WHERE id = %s FOR SHARE", (operator_id,)).fetchone()
    profile = db.execute("SELECT operator_type, name FROM operator_profiles WHERE account_id = %s FOR SHARE", (operator_id,)).fetchone()
    station_revision = next((revision_id for target, revision_id in revisions if target == "station"), None)
    station = db.execute("""
        SELECT address FROM station_revisions WHERE station_id = %s AND (%s::uuid IS NULL OR id = %s)
        ORDER BY is_published DESC, created_at DESC, id DESC LIMIT 1
    """, (station_id, station_revision, station_revision)).fetchone()
    rules = db.execute("SELECT * FROM verification_settings WHERE id FOR SHARE").fetchone()
    policy = document_policy(profile["operator_type"], rules)
    automatic = automatic_operator_verification()
    captured_reviews: list[UUID] = []
    if automatic:
        documents = db.execute("""
            SELECT id, document_type, ai_consent FROM operator_documents WHERE operator_id = %s AND is_current
            AND document_type = ANY(%s) ORDER BY document_type
        """, (operator_id, policy.required_documents)).fetchall()
        provided = {document["document_type"] for document in documents if document["ai_consent"]}
        missing = [DOCUMENT_LABELS[kind] for kind in policy.required_documents if kind not in provided]
        if missing:
            raise HTTPException(409, "Upload and confirm the required operator documents first: " + ", ".join(missing) + ".")
        for document in documents:
            review = queue_operator_review(db, document, profile["name"], account["display_name"], station["address"] if station else "")
            if review is None:
                raise HTTPException(409, "A station address is required to check the property permission.")
            captured_reviews.append(review)
    prior = db.execute("""
        SELECT count(DISTINCT s.id) AS count FROM stations s JOIN station_revisions r ON r.station_id = s.id
        WHERE s.operator_id = %s AND r.approval_status = 'approved'
    """, (operator_id,)).fetchone()["count"]
    charger_count = sum(target == "charger" for target, _ in revisions)
    for target, revision_id in revisions:
        required = policy.station_documents if target == "station" else policy.charger_documents
        snapshot = {**rules, "required_documents": [*policy.required_documents, *required],
                    "prior_approval_count": prior, "batch_charger_count": charger_count, "technical_policy": TECHNICAL_POLICY}
        if automatic:
            snapshot["verification_mode"] = "operator_ai"
            snapshot["technical_policy"] = {**TECHNICAL_POLICY, "duplicate_gallery_across_stations": True}
        elif target == "station" and gallery_review_required:
            snapshot["gallery_review_required"] = True
        verification = uuid4()
        db.execute("""
            INSERT INTO listing_verifications (id, station_revision_id, charger_revision_id, rules_snapshot, model_version,
                                               submitted_business_name, submitted_contact_name, submitted_station_address)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
        """, (verification, revision_id if target == "station" else None, revision_id if target == "charger" else None,
              Jsonb(snapshot), "operator-document-ai-v1+listing-rules-v1" if automatic else "synthetic-fixture-v2+listing-rules-v1",
              profile["name"], account["display_name"], station["address"] if station else None))
        db.execute("""
            INSERT INTO verification_operator_documents (verification_id, document_id)
            SELECT %s, id FROM operator_documents WHERE operator_id = %s AND is_current
        """, (verification, operator_id))
        if captured_reviews:
            with db.cursor() as cursor:
                cursor.executemany("""
                    INSERT INTO verification_operator_ai_reviews (verification_id, review_id) VALUES (%s,%s)
                """, [(verification, review) for review in captured_reviews])


def operator_verification_findings(row: Row) -> list[str]:
    rules = row["rules_snapshot"] or {}
    if rules.get("verification_mode") == "operator_ai":
        return row["findings"]
    if rules.get("operator_explanation_detail", "detailed") == "detailed":
        return row["findings"]
    outcome = row["verification_outcome"]
    categories = {
        "pass": "Evidence passed preliminary verification.",
        "fail": "Evidence needs correction.",
        "manual": "Evidence requires manual review.",
        "error": "Verification could not be completed.",
    }
    if outcome not in categories:
        return []
    findings = [categories[outcome]]
    check_outcomes = {check["outcome"] for check in row["checks"]}
    if "missing" in check_outcomes:
        findings.append("One or more required documents are missing.")
    if "duplicate" in check_outcomes:
        findings.append("Duplicate evidence requires manual review.")
    if any(check["outcome"] == "manual" for check in row.get("technical_checks", [])):
        findings.append("Listing specifications, location or gallery evidence require manual review.")
    if rules.get("prior_approval_count", 0) < rules.get("prior_approvals", 1):
        findings.append("The operator has not met the minimum prior approvals.")
    if rules.get("batch_charger_count", 1) > rules.get("max_auto_chargers", 1):
        findings.append("Submission exceeds the automatic decision batch limit.")
    if rules.get("gallery_review_required"):
        findings.append("Gallery photo changes require manual review.")
    return findings
