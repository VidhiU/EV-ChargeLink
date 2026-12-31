from typing import Literal
from unicodedata import category, normalize

from pydantic import BaseModel

from app.evidence import DocumentType


ComparisonField = Literal["business_name", "contact_name", "station_address"]
ComparisonOutcome = Literal["match", "possible_mismatch", "not_found", "uncertain", "not_submitted"]
COMPARABLE_FIELDS: dict[DocumentType, tuple[ComparisonField, ...]] = {
    "business_registration": ("business_name",),
    "signatory_id": ("contact_name",),
    "identity_proof": ("contact_name",),
    "property_permission": ("contact_name", "station_address"),
    "utility_bill": ("station_address",),
}
COMPANY_ABBREVIATIONS = {"pvt": "private", "ltd": "limited"}
STREET_ABBREVIATIONS = {"rd": "road", "ave": "avenue", "apt": "apartment", "bldg": "building"}
ABBREVIATIONS = {"business_name": COMPANY_ABBREVIATIONS, "station_address": STREET_ABBREVIATIONS}


class SubmittedDetails(BaseModel):
    business_name: str | None
    contact_name: str | None
    station_address: str | None


class DocumentFieldCheck(BaseModel):
    field: ComparisonField
    outcome: ComparisonOutcome


def words(value: str) -> list[str]:
    value = normalize("NFKC", value).casefold()
    return "".join(character if character.isalnum() or category(character).startswith("M") else " "
                   for character in value).split()


def compare_value(field: ComparisonField, expected: str | None, extracted: str | None,
                  observed_pages: list[str], comparable: bool) -> ComparisonOutcome:
    expected_words = words(expected or "")
    if not expected_words:
        return "not_submitted"
    if not comparable:
        return "uncertain"
    extracted_words = words(extracted or "")
    if not extracted_words:
        return "not_found"
    quote = f" {' '.join(extracted_words)} "
    if not any(quote in page for page in observed_pages):
        return "uncertain"

    abbreviations = ABBREVIATIONS.get(field, {})
    expected_words = [abbreviations.get(word, word) for word in expected_words]
    extracted_words = [abbreviations.get(word, word) for word in extracted_words]
    if field == "station_address" and len(extracted_words) < 3:
        return "uncertain"
    if expected_words == extracted_words:
        return "match"
    if field == "station_address" and len(extracted_words) < len(expected_words):
        expected_order = iter(expected_words)
        if all(word in expected_order for word in extracted_words):
            return "uncertain"
    return "possible_mismatch"


def check_submitted_details(document_type: DocumentType, submitted: SubmittedDetails, *, comparable: bool,
                            scanned_pages: list[str], name: str | None = None,
                            site_address: str | None = None) -> list[DocumentFieldCheck]:
    fields = COMPARABLE_FIELDS.get(document_type, ())
    if not fields:
        return []
    observed_pages = [f" {' '.join(words(page))} " for page in scanned_pages]
    return [DocumentFieldCheck(field=field, outcome=compare_value(
        field, getattr(submitted, field), site_address if field == "station_address" else name,
        observed_pages, comparable)) for field in fields]
