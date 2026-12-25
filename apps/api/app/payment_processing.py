"""Shared payment transitions for signed webhooks, checkout verification and reconciliation."""

import json
from datetime import UTC, datetime
from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import BaseModel, Field, StringConstraints, ValidationError

from app.database import Connection, Row
from app.events import audit, notify, notify_admins
from app.payment_gateway import GatewayProvider, local_signing_key, signature, signature_matches


Reference = Annotated[str, StringConstraints(min_length=1, max_length=160, pattern=r"^[A-Za-z0-9_-]+$")]
Amount = Annotated[int, Field(strict=True, gt=0, le=100_000_000_000)]


class PaymentEntity(BaseModel):
    id: Reference
    order_id: Reference
    amount: Amount
    currency: Literal["INR"]
    status: Literal["authorized", "captured", "failed", "refunded"]
    amount_refunded: int = Field(default=0, ge=0)
    request_id: UUID | None = None


class RefundEntity(BaseModel):
    id: Reference
    payment_id: Reference
    amount: Amount
    currency: Literal["INR"]
    status: Literal["pending", "processed", "failed"]
    receipt: str | None = None


class PayoutEntity(BaseModel):
    id: Reference
    amount: Amount
    currency: Literal["INR"]
    status: Literal["queued", "pending", "processing", "initiated", "processed", "failed", "rejected", "cancelled", "reversed"]
    reference_id: str | None = None
    fund_account_id: str | None = None


def uuid_or_none(value: str | None) -> UUID | None:
    try:
        return UUID(value) if value else None
    except ValueError:
        return None


def booking_for_payment(db: Connection, booking_id: UUID) -> Row:
    return db.execute("""
        SELECT b.*, s.operator_id FROM bookings b JOIN booking_slots sl ON sl.id = b.slot_id
        JOIN chargers c ON c.id = sl.charger_id JOIN stations s ON s.id = c.station_id
        WHERE b.id = %s FOR UPDATE OF b
    """, (booking_id,)).fetchone()


def record_attempt(db: Connection, payment: Row, request_id: UUID, status: str) -> None:
    db.execute("""
        INSERT INTO payment_attempts (id, booking_id, request_id, status, amount_paise, gateway_payment_id)
        VALUES (%s,%s,%s,%s,%s,%s)
        ON CONFLICT (gateway_payment_id) DO UPDATE SET status = EXCLUDED.status, amount_paise = EXCLUDED.amount_paise,
            created_at = CASE WHEN payment_attempts.status <> EXCLUDED.status THEN now() ELSE payment_attempts.created_at END
    """, (uuid4(), payment["booking_id"], request_id, status, payment["amount_paise"], payment["id"]))


def apply_payment(db: Connection, provider: GatewayProvider, entity: PaymentEntity) -> str:
    order = db.execute("SELECT * FROM gateway_orders WHERE provider = %s AND provider_order_id = %s",
                       (provider, entity.order_id)).fetchone()
    if order is None:
        return "unmatched_order"
    booking = booking_for_payment(db, order["booking_id"])
    payment = db.execute("SELECT * FROM gateway_payments WHERE provider = %s AND provider_reference = %s FOR UPDATE",
                         (provider, entity.id)).fetchone()
    if payment and (payment["booking_id"] != order["booking_id"] or payment["amount_paise"] != entity.amount):
        return "payment_mismatch"
    if payment and (payment["status"] == "captured" or payment["status"] == "failed" and entity.status == "authorized"):
        return "already_recorded"
    status = "captured" if entity.status == "refunded" else entity.status
    if payment is None:
        payment = db.execute("""
            INSERT INTO gateway_payments (id, booking_id, provider, provider_reference, status, amount_paise, captured_at)
            VALUES (%s,%s,%s,%s,%s,%s, CASE WHEN %s = 'captured' THEN now() ELSE NULL END) RETURNING *
        """, (uuid4(), booking["id"], provider, entity.id, status, entity.amount, status)).fetchone()
    elif payment["status"] != status:
        db.execute("""
            UPDATE gateway_payments SET status = %s, local_capture_at = NULL, captured_at = CASE WHEN %s = 'captured' THEN now() ELSE captured_at END
            WHERE id = %s
        """, (status, status, payment["id"]))
    request_id = entity.request_id if provider == "local_test" and entity.request_id else payment["id"]
    if status == "authorized":
        return "awaiting_capture"
    if status == "failed":
        record_attempt(db, payment, request_id, "declined")
        return "declined"

    now = datetime.now(UTC)
    valid = (booking["status"] == "pending_payment" and booking["hold_expires_at"] > now
             and entity.amount == booking["amount_paise"] == order["amount_paise"]
             and entity.status == "captured" and entity.amount_refunded == 0)
    if valid:
        record_attempt(db, payment, request_id, "captured")
        db.execute("UPDATE gateway_payments SET accepted = true WHERE id = %s", (payment["id"],))
        db.execute("UPDATE bookings SET status = 'confirmed', confirmed_at = %s WHERE id = %s", (now, booking["id"]))
        notify(db, booking["driver_id"], f"confirmed:{booking['id']}", "Your charging reservation is confirmed.",
               f"/driver/bookings/{booking['id']}")
        notify(db, booking["operator_id"], f"confirmed:{booking['id']}", "A driver confirmed a new reservation.", "/operator/bookings")
        audit(db, "gateway_payment_captured", booking["id"], data={"provider": provider, "reference": entity.id, "amount_paise": entity.amount})
        return "confirmed"
    if booking["status"] == "pending_payment" and booking["hold_expires_at"] <= now:
        db.execute("UPDATE bookings SET status = 'expired' WHERE id = %s", (booking["id"],))
    reason = "The payment was captured after the reservation became unavailable, or its amount or state did not match the reservation."
    request_gateway_refund(db, payment, booking, reason, "extra_capture")
    audit(db, "gateway_extra_capture", booking["id"], reason=reason, data={"provider": provider, "reference": entity.id})
    return "refund_requested"


def request_gateway_refund(db: Connection, payment: Row, booking: Row, reason: str,
                           kind: Literal["booking", "extra_capture"]) -> None:
    refund = db.execute("""
        INSERT INTO gateway_refunds (id, payment_id, amount_paise, reason, kind)
        VALUES (%s,%s,%s,%s,%s) ON CONFLICT (payment_id) DO NOTHING RETURNING *
    """, (uuid4(), payment["id"], payment["amount_paise"], reason, kind)).fetchone()
    if refund is None:
        return
    if kind == "booking":
        db.execute("""
            INSERT INTO booking_refunds (booking_id, amount_paise, reason, gateway_refund_id, status, processed_at)
            VALUES (%s, %s, %s, %s, 'pending', NULL) ON CONFLICT (booking_id) DO NOTHING
        """, (booking["id"], refund["amount_paise"], reason, refund["id"]))
    notify(db, booking["driver_id"], f"refund:requested:{refund['id']}", "A full test payment refund has been requested.",
           f"/driver/bookings/{booking['id']}")
    if payment["provider"] == "local_test":
        local_event(db, "refund.processed", "refund", {
            "id": f"rfnd_local_{refund['id'].hex}", "payment_id": payment["provider_reference"],
            "amount": refund["amount_paise"], "currency": "INR", "status": "processed", "receipt": str(refund["id"]),
        })


def apply_refund(db: Connection, provider: GatewayProvider, entity: RefundEntity) -> str:
    candidate = db.execute("""
        SELECT r.id, p.booking_id FROM gateway_refunds r JOIN gateway_payments p ON p.id = r.payment_id
        WHERE p.provider = %s AND p.provider_reference = %s AND (r.id = %s OR r.provider_reference = %s)
    """, (provider, entity.payment_id, uuid_or_none(entity.receipt), entity.id)).fetchone()
    if candidate is None:
        return "unmatched_refund"
    booking = booking_for_payment(db, candidate["booking_id"])
    refund = db.execute("SELECT * FROM gateway_refunds WHERE id = %s FOR UPDATE", (candidate["id"],)).fetchone()
    if refund["amount_paise"] != entity.amount or refund["provider_reference"] not in (None, entity.id):
        return "refund_mismatch"
    if refund["status"] == "processed" or refund["status"] == "failed" and entity.status == "pending":
        return "already_recorded"
    state = "processing" if entity.status == "pending" else entity.status
    if refund["status"] == state and refund["provider_reference"] == entity.id:
        return "already_recorded"
    db.execute("""
        UPDATE gateway_refunds SET status = %s, provider_reference = %s,
            processed_at = CASE WHEN %s = 'processed' THEN now() ELSE processed_at END,
            next_check_at = now() + interval '30 seconds' WHERE id = %s
    """, (state, entity.id, state, refund["id"]))
    if refund["kind"] == "booking":
        db.execute("""
            UPDATE booking_refunds SET status = %s, processed_at = CASE WHEN %s = 'processed' THEN now() ELSE NULL END
            WHERE gateway_refund_id = %s
        """, ("pending" if state == "processing" else state, state, refund["id"]))
        if state == "processed":
            db.execute("""
                UPDATE bookings SET status = 'completed', settled_at = coalesce(settled_at, now())
                WHERE id = %s AND status = 'confirmed'
            """, (booking["id"],))
    if state == "processed":
        key = f"refund:{booking['id']}" if refund["kind"] == "booking" else f"refund:processed:{refund['id']}"
        notify(db, booking["driver_id"], key, "Your test payment was refunded in full.",
               f"/driver/bookings/{booking['id']}")
    elif state == "failed":
        notify_admins(db, f"refund:failed:{refund['id']}", "A test gateway refund requires review.",
                      f"/admin/payments/exceptions/refund/{refund['id']}")
        notify(db, booking["driver_id"], f"refund:failed:{refund['id']}", "Your refund requires further review.",
               f"/driver/bookings/{booking['id']}")
    audit(db, f"gateway_refund_{state}", booking["id"], data={"provider": provider, "reference": entity.id, "amount_paise": entity.amount})
    return state


def apply_payout(db: Connection, provider: GatewayProvider, entity: PayoutEntity) -> str:
    row = db.execute("""
        SELECT * FROM withdrawals WHERE payout_provider = %s AND (id = %s OR payout_reference = %s) FOR UPDATE
    """, (provider, uuid_or_none(entity.reference_id), entity.id)).fetchone()
    if not row:
        return "unmatched_payout"
    if (row["amount_paise"] != entity.amount or row["payout_reference"] not in (None, entity.id)
            or entity.reference_id is not None and entity.reference_id != str(row["id"])
            or provider == "razorpayx_test" and row["payout_fund_account_id"] != entity.fund_account_id):
        return "payout_mismatch"
    if row["payout_status"] in ("failed", "reversed") or row["payout_status"] == "processed" and entity.status != "reversed":
        return "already_recorded"
    state = {"pending": "queued", "initiated": "processing", "cancelled": "failed", "rejected": "failed"}.get(entity.status, entity.status)
    if state == row["payout_status"] and row["payout_reference"] == entity.id:
        return "already_recorded"
    status = "paid" if state == "processed" else "rejected" if state in ("failed", "reversed") else "requested"
    db.execute("""
        UPDATE withdrawals SET payout_status = %s, payout_reference = %s, status = %s,
            payout_next_check_at = now() + interval '30 seconds' WHERE id = %s
    """, (state, entity.id, status, row["id"]))
    if status in ("paid", "rejected"):
        notify(db, row["operator_id"], f"withdrawal:{row['id']}:{state}",
               f"Your test payout was {state}." if status == "paid" else f"Your test payout was {state}. Its amount is available in your wallet again.",
               "/operator/withdrawals")
    audit(db, f"gateway_payout_{state}", row["id"], data={"provider": provider, "reference": entity.id, "amount_paise": entity.amount})
    return state


def ingest_event(db: Connection, provider: GatewayProvider, raw: bytes, event_id: str, received_signature: str, secret: bytes) -> str:
    if not signature_matches(secret, raw, received_signature):
        raise HTTPException(401, "Invalid gateway event signature.")
    if not 0 < len(event_id) <= 160:
        raise HTTPException(422, "Gateway event ID is required.")
    try:
        envelope = json.loads(raw)
        kind = envelope["event"]
        if not isinstance(kind, str) or len(kind) > 100:
            raise ValueError("Invalid event type")
        payload = envelope.get("payload", {})
        entity = None
        if kind in ("payment.captured", "payment.failed", "payment.authorized", "order.paid"):
            entity = PaymentEntity.model_validate(payload["payment"]["entity"])
            expected = "captured" if kind == "order.paid" else kind.split(".")[1]
            if entity.status != expected:
                raise ValueError("Payment status does not match event")
        elif kind in ("refund.created", "refund.processed", "refund.failed"):
            entity = RefundEntity.model_validate(payload["refund"]["entity"])
        elif kind in ("payout.queued", "payout.pending", "payout.initiated", "payout.processed", "payout.failed", "payout.reversed", "payout.rejected", "payout.cancelled", "payout.updated"):
            entity = PayoutEntity.model_validate(payload["payout"]["entity"])
        if provider == "razorpay_test" and isinstance(entity, PayoutEntity) or provider == "razorpayx_test" and isinstance(entity, (PaymentEntity, RefundEntity)):
            raise ValueError("Wrong provider event type")
    except (ValueError, KeyError, TypeError, AttributeError, ValidationError) as error:
        raise HTTPException(422, "Invalid gateway event payload.") from error
    return record_event(db, provider, event_id, kind, sha256(raw).hexdigest(), entity)


def record_event(db: Connection, provider: GatewayProvider, event_id: str, kind: str, digest: str,
                 entity: PaymentEntity | RefundEntity | PayoutEntity | None) -> str:
    inserted = db.execute("""
        INSERT INTO gateway_events (provider, event_id, event_type, entity_reference, body_digest)
        VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING event_id
    """, (provider, event_id, kind, entity.id if entity else None, digest)).fetchone()
    if not inserted:
        existing = db.execute("SELECT body_digest FROM gateway_events WHERE provider = %s AND event_id = %s",
                              (provider, event_id)).fetchone()
        if existing["body_digest"] != digest:
            raise HTTPException(409, "Gateway event ID was reused for a different payload.")
        return "duplicate"
    outcome = "ignored"
    if isinstance(entity, PaymentEntity):
        outcome = apply_payment(db, provider, entity)
    elif isinstance(entity, RefundEntity):
        outcome = apply_refund(db, provider, entity)
    elif isinstance(entity, PayoutEntity):
        outcome = apply_payout(db, provider, entity)
    db.execute("UPDATE gateway_events SET outcome = %s WHERE provider = %s AND event_id = %s", (outcome, provider, event_id))
    return outcome


def reconcile_entity(db: Connection, provider: GatewayProvider, entity: PaymentEntity | RefundEntity | PayoutEntity) -> str:
    raw = entity.model_dump_json().encode()
    digest = sha256(raw).hexdigest()
    kind = "reconcile.payment" if isinstance(entity, PaymentEntity) else "reconcile.refund" if isinstance(entity, RefundEntity) else "reconcile.payout"
    return record_event(db, provider, f"reconcile-{digest}", kind, digest, entity)


def local_event(db: Connection, kind: str, entity_name: str, entity: dict) -> str:
    raw = json.dumps({"event": kind, "payload": {entity_name: {"entity": entity}}}, sort_keys=True).encode()
    secret = local_signing_key()
    return ingest_event(db, "local_test", raw, f"local-{entity['id']}-{kind}", signature(secret, raw), secret)
