from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, ValidationError

from app.auth import Admin
from app.database import Connection, Db, Row
from app.events import audit
from app.payment_gateway import GatewayError, GatewayProvider, RazorpayClient, test_credentials
from app.payment_processing import PayoutEntity, RefundEntity, reconcile_entity


router = APIRouter(prefix="/admin/payments/exceptions", tags=["payment exceptions"])
ExceptionKind = Literal["refund", "payout"]
PAGE_SIZE = 25


class ExceptionPosition(BaseModel):
    id: UUID
    kind: ExceptionKind
    opened_at: AwareDatetime


class PaymentException(ExceptionPosition):
    provider: GatewayProvider
    provider_reference: str | None
    amount_paise: int
    status: str
    failed_attempts: int
    is_open: bool
    booking_id: UUID | None
    operator_id: UUID
    operator_name: str


class PaymentExceptionFilters(BaseModel):
    kind: ExceptionKind | None = None
    q: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""
    cursor: str | None = Field(default=None, max_length=200)


class PaymentExceptionPage(BaseModel):
    cases: list[PaymentException]
    older_cursor: str | None


class ExceptionActivity(BaseModel):
    id: str
    source: Literal["gateway", "admin"]
    action: str
    outcome: str | None
    observed_status: str | None
    actor_name: str | None
    created_at: AwareDatetime


class PaymentExceptionDetail(PaymentException):
    reason: str | None
    refund_kind: Literal["booking", "extra_capture"] | None
    payment_reference: str | None
    next_check_at: AwareDatetime | None
    can_recheck: bool
    activity: list[ExceptionActivity]


class ExceptionRecheck(BaseModel):
    provider_status: str


REFUND_CASES = """
    SELECT 'refund' AS kind, r.id, r.created_at AS opened_at, p.provider, r.provider_reference,
           r.amount_paise, r.status, r.attempts AS failed_attempts, r.status = 'failed' AS is_open,
           p.booking_id, t.operator_id, o.name AS operator_name, r.reason, r.kind AS refund_kind,
           p.provider_reference AS payment_reference, NULL::text AS fund_account_id,
           CASE WHEN r.status IN ('queued','processing') THEN r.next_check_at END AS next_check_at
    FROM gateway_refunds r JOIN gateway_payments p ON p.id = r.payment_id
    JOIN bookings b ON b.id = p.booking_id JOIN booking_slots s ON s.id = b.slot_id
    JOIN chargers c ON c.id = s.charger_id JOIN stations t ON t.id = c.station_id
    JOIN operator_profiles o ON o.account_id = t.operator_id
"""

PAYOUT_CASES = """
    SELECT 'payout' AS kind, w.id, coalesce(w.decided_at, w.created_at) AS opened_at,
           w.payout_provider AS provider, w.payout_reference AS provider_reference,
           w.amount_paise, w.payout_status AS status, w.payout_attempts AS failed_attempts,
           w.payout_status IN ('queued','processing') AND
             (w.payout_attempts >= 3 OR coalesce(w.decided_at, w.created_at) <= now() - interval '15 minutes') AS is_open,
           NULL::uuid AS booking_id, w.operator_id, o.name AS operator_name, w.reason, NULL::text AS refund_kind,
           NULL::text AS payment_reference, w.payout_fund_account_id AS fund_account_id,
           CASE WHEN w.payout_status IN ('queued','processing') THEN w.payout_next_check_at END AS next_check_at
    FROM withdrawals w JOIN operator_profiles o ON o.account_id = w.operator_id
    WHERE w.payout_provider IS NOT NULL AND w.payout_status IS NOT NULL
"""


@router.get("")
def payment_exceptions(_: Admin, db: Db, filters: Annotated[PaymentExceptionFilters, Query()]) -> PaymentExceptionPage:
    try:
        cursor = ExceptionPosition.model_validate_json(filters.cursor) if filters.cursor is not None else None
    except ValidationError as error:
        raise HTTPException(422, "This payment exceptions page link is invalid.") from error
    rows = db.execute("WITH cases AS NOT MATERIALIZED (" + REFUND_CASES + " UNION ALL " + PAYOUT_CASES + """
        )
        SELECT * FROM cases WHERE is_open AND (%(kind)s::text IS NULL OR kind = %(kind)s)
          AND (%(before_at)s::timestamptz IS NULL OR (opened_at, id, kind) < (%(before_at)s, %(before_id)s, %(before_kind)s))
          AND (%(q)s = '' OR strpos(id::text, %(q)s) > 0 OR strpos(lower(operator_name), %(q)s) > 0
               OR strpos(lower(coalesce(provider_reference, '')), %(q)s) > 0
               OR strpos(coalesce(booking_id::text, ''), %(q)s) > 0)
        ORDER BY opened_at DESC, id DESC, kind DESC LIMIT %(limit)s
    """, {"kind": filters.kind, "q": filters.q.lower(), "before_at": cursor.opened_at if cursor else None,
          "before_id": cursor.id if cursor else None, "before_kind": cursor.kind if cursor else None,
          "limit": PAGE_SIZE + 1}).fetchall()
    older = None
    if len(rows) > PAGE_SIZE:
        rows.pop()
        older = ExceptionPosition.model_validate(rows[-1]).model_dump_json()
    return PaymentExceptionPage(cases=[PaymentException.model_validate(row) for row in rows], older_cursor=older)


def exception_case(db: Connection, kind: ExceptionKind, case_id: UUID) -> Row:
    query = REFUND_CASES + " WHERE r.id = %s" if kind == "refund" else PAYOUT_CASES + " AND w.id = %s"
    row = db.execute(query, (case_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Payment case not found.")
    return row


def can_recheck(row: Row) -> bool:
    provider = "razorpay_test" if row["kind"] == "refund" else "razorpayx_test"
    return bool(row["is_open"] and row["provider"] == provider and row["provider_reference"])


@router.get("/{kind}/{case_id}")
def payment_exception_detail(kind: ExceptionKind, case_id: UUID, _: Admin, db: Db) -> PaymentExceptionDetail:
    row = exception_case(db, kind, case_id)
    activity = db.execute("""
        SELECT event_id AS id, 'gateway' AS source, event_type AS action, outcome,
               NULL::text AS observed_status, NULL::text AS actor_name, received_at AS created_at
        FROM gateway_events WHERE provider = %(provider)s AND entity_reference = %(reference)s
        UNION ALL
        SELECT l.id::text, 'admin', l.action, l.data->>'outcome', l.data->>'provider_status', a.display_name, l.created_at
        FROM audit_log l LEFT JOIN accounts a ON a.id = l.actor_id
        WHERE l.target_id = %(id)s AND l.action = 'payment_exception_rechecked' AND l.data->>'kind' = %(kind)s
        ORDER BY created_at DESC, source, id DESC LIMIT 25
    """, {"provider": row["provider"], "reference": row["provider_reference"], "id": case_id, "kind": kind}).fetchall()
    return PaymentExceptionDetail(**row, can_recheck=can_recheck(row), activity=activity)


def read_provider_status(row: Row) -> RefundEntity | PayoutEntity:
    reference = row["provider_reference"]
    if row["kind"] == "refund":
        client = RazorpayClient(test_credentials("RAZORPAY_TEST"))
        entity = RefundEntity.model_validate(client.fetch_refund(row["payment_reference"], reference))
        if entity.payment_id != row["payment_reference"]:
            raise GatewayError("Refund payment reference mismatch.")
    else:
        client = RazorpayClient(test_credentials("RAZORPAYX_TEST"))
        entity = PayoutEntity.model_validate(client.fetch_payout(reference))
        if entity.reference_id != str(row["id"]) or entity.fund_account_id != row["fund_account_id"]:
            raise GatewayError("Payout destination or request mismatch.")
    if entity.id != reference or entity.amount != row["amount_paise"]:
        raise GatewayError("Provider reference or amount mismatch.")
    return entity


@router.post("/{kind}/{case_id}/recheck")
def recheck_payment_exception(kind: ExceptionKind, case_id: UUID, admin: Admin, db: Db) -> ExceptionRecheck:
    row = exception_case(db, kind, case_id)
    if not can_recheck(row):
        raise HTTPException(409, "Rechecking requires an open case with a Razorpay test reference.")
    try:
        entity = read_provider_status(row)
    except (GatewayError, ValidationError) as error:
        audit(db, "payment_exception_rechecked", case_id, admin["id"], "Provider status check failed.",
              data={"kind": kind, "outcome": "check_failed"})
        db.commit()
        raise HTTPException(503, "The test gateway did not return a matching record. Try checking again later.") from error

    outcome = reconcile_entity(db, row["provider"], entity)
    audit(db, "payment_exception_rechecked", case_id, admin["id"], "Provider status rechecked.",
          data={"kind": kind, "outcome": outcome, "provider_status": entity.status})
    db.commit()
    return ExceptionRecheck(provider_status=entity.status)
