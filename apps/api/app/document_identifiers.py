import hmac
import re
from typing import Literal
from unicodedata import normalize
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.evidence import DocumentType
from app.tokens import jwt_signing_key


IdentifierKind = Literal["cin", "gstin", "udyam", "pan", "aadhaar"]
IdentifierSubject = Literal["business", "holder", "grantee"]
IdentifierOutcome = Literal["format_ok", "invalid_format", "missing", "masked", "uncertain"]
PAN = r"[A-Z]{3}[ABCFGHJLPT][A-Z][0-9]{4}[A-Z]"
FORMATS = {
    "cin": re.compile(r"[LU][0-9]{5}[A-Z]{2}[0-9]{4}[A-Z]{3}[0-9]{6}"),
    "gstin": re.compile(rf"[0-9]{{2}}{PAN}[1-9A-Z][A-Z][A-Z0-9]"),
    "udyam": re.compile(r"UDYAM[A-Z]{2}[0-9]{9}"),
    "pan": re.compile(PAN),
    "aadhaar": re.compile(r"[2-9][0-9]{11}"),
}
SUBJECTS: dict[DocumentType, IdentifierSubject] = {
    "business_registration": "business",
    "signatory_id": "holder",
    "identity_proof": "holder",
    "property_permission": "grantee",
}
PERSONAL_KINDS = ("pan", "aadhaar")
REGISTRATION_KINDS = ("cin", "gstin", "udyam")
SEPARATORS = re.compile(r"[\s\-‐‑–]+")
MASKED_AADHAAR = re.compile(r"[X*•]{8}[0-9]{4}")


class ExtractedIdentifier(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    kind: IdentifierKind
    subject: IdentifierSubject
    value: str | None = Field(default=None, max_length=64)


class IdentifierCheck(BaseModel):
    kind: IdentifierKind | None = None
    outcome: IdentifierOutcome


class IdentifierComparison(BaseModel):
    kind: IdentifierKind
    outcome: Literal["match", "possible_mismatch"]


def from_scan(value: str, pages: list[str]) -> bool:
    pattern = r"[\s\-‐‑–]*".join(re.escape(character) for character in value)
    pattern = re.compile(rf"(?<![A-Z0-9*•]){pattern}(?![A-Z0-9*•])")
    return any(pattern.search(page) for page in pages)


def check_identifiers(document_type: DocumentType, comparable: bool, candidates: list[ExtractedIdentifier],
                      scanned_pages: list[str]) -> tuple[list[IdentifierCheck], dict[IdentifierKind, str]]:
    subject = SUBJECTS.get(document_type)
    if subject is None:
        return [], {}
    if not comparable:
        return [IdentifierCheck(outcome="uncertain")], {}
    allowed = (*REGISTRATION_KINDS, "pan") if subject == "business" else PERSONAL_KINDS
    pages = [normalize("NFKC", page).upper() for page in scanned_pages]
    checks = []
    valid_numbers = {}
    for kind in allowed:
        extracted = [candidate for candidate in candidates if candidate.kind == kind and candidate.subject == subject]
        if not extracted:
            continue
        values = {SEPARATORS.sub("", normalize("NFKC", candidate.value).upper()) for candidate in extracted if candidate.value}
        values.discard("")
        if not values:
            checks.append(IdentifierCheck(kind=kind, outcome="missing"))
            continue
        if len(values) != 1:
            checks.append(IdentifierCheck(kind=kind, outcome="uncertain"))
            continue
        value = next(iter(values))
        if not from_scan(value, pages):
            outcome = "uncertain"
        elif (kind == "aadhaar" and MASKED_AADHAAR.fullmatch(value)) or "*" in value or "•" in value:
            outcome = "masked"
        elif FORMATS[kind].fullmatch(value):
            outcome = "format_ok"
            valid_numbers[kind] = value
        else:
            outcome = "invalid_format"
        checks.append(IdentifierCheck(kind=kind, outcome=outcome))
    if subject == "business" and not any(check.kind in REGISTRATION_KINDS for check in checks):
        checks.insert(0, IdentifierCheck(outcome="missing"))
    elif subject == "holder" and not checks:
        checks.append(IdentifierCheck(outcome="missing"))
    return checks, valid_numbers


def scoped_identifier_key(verification_id: UUID) -> bytes:
    return hmac.digest(jwt_signing_key(), b"chargelink-review-identifiers-v1\0" + verification_id.bytes, "sha256")


def identifier_key_tag(key: bytes) -> str:
    return hmac.digest(key, b"key-tag", "sha256").hex()


def fingerprint_identifiers(key: bytes, values: dict[IdentifierKind, str]) -> dict:
    if not values:
        return {}
    return {"key": identifier_key_tag(key), "values": {
        kind: hmac.digest(key, f"value:{kind}:{value}".encode("ascii"), "sha256").hex()
        for kind, value in values.items()
    }}


def compare_identity_evidence(identity: dict, permission: dict) -> list[IdentifierComparison]:
    return [IdentifierComparison(kind=kind, outcome="match" if hmac.compare_digest(identity[kind], permission[kind])
                                  else "possible_mismatch")
            for kind in PERSONAL_KINDS if kind in identity and kind in permission]
