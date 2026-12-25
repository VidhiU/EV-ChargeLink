from datetime import UTC, datetime
from os import getenv
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, SecretStr, ValidationError

from app.auth import Admin, Driver, require_development
from app.bookings import BookingView, TestPaymentInput, TestPaymentView, booking_view, driver_booking
from app.database import Connection, Db, Row
from app.payment_gateway import (GatewayError, GatewayProvider, PaymentProvider, RazorpayClient, checkout_provider,
                                 payout_provider, signature_matches, test_credentials)
from app.payment_processing import PaymentEntity, Reference, ingest_event, local_event, reconcile_entity


router = APIRouter(tags=["payment gateway"])


class CheckoutView(BaseModel):
    provider: PaymentProvider
    order_id: str | None
    public_key: str | None
    amount_paise: int
    currency: str = "INR"
    awaiting_capture: bool = False


class CheckoutConfirmation(BaseModel):
    order_id: Reference
    payment_id: Reference
    signature: SecretStr


class GatewayEventRecord(BaseModel):
    provider: str
    event_type: str
    entity_reference: str | None
    outcome: str
    received_at: datetime


class GatewayOverview(BaseModel):
    checkout_provider: str
    payout_provider: str
    waiting_captures: int
    pending_refunds: int
    failed_refunds: int
    pending_payouts: int
    events: list[GatewayEventRecord]


def gateway_unavailable(error: GatewayError) -> HTTPException:
    return HTTPException(503, str(error))


def held_booking(db: Connection, booking: Row) -> None:
    if booking["status"] == "pending_payment" and booking["hold_expires_at"] > datetime.now(UTC):
        return
    if booking["status"] == "pending_payment":
        db.execute("UPDATE bookings SET status = 'expired' WHERE id = %s", (booking["id"],))
        db.commit()
    raise HTTPException(409, "The hold has expired or has already been paid. Choose an available slot.")


def checkout_order(db: Connection, booking: Row, *, local_only: bool = False) -> Row:
    order = db.execute("SELECT * FROM gateway_orders WHERE booking_id = %s", (booking["id"],)).fetchone()
    if order:
        if local_only and order["provider"] != "local_test":
            raise HTTPException(409, "Use the gateway checkout already linked to this booking.")
        return order
    try:
        provider = checkout_provider()
    except GatewayError as error:
        raise gateway_unavailable(error) from error
    if local_only and provider != "local_test":
        raise HTTPException(409, "This booking requires Razorpay test checkout.")
    return db.execute("""
        INSERT INTO gateway_orders (booking_id, provider, provider_order_id, amount_paise)
        VALUES (%s,%s,%s,%s) RETURNING *
    """, (booking["id"], provider, f"order_local_{booking['id'].hex}" if provider == "local_test" else None,
          booking["amount_paise"])).fetchone()


def checkout_view(db: Connection, booking: Row, order: Row | None) -> CheckoutView:
    provider = order["provider"] if order else checkout_provider()
    key = test_credentials("RAZORPAY_TEST").key_id if provider == "razorpay_test" else None
    awaiting = bool(order and db.execute("""
        SELECT 1 FROM gateway_payments WHERE booking_id = %s AND status = 'authorized' LIMIT 1
    """, (booking["id"],)).fetchone())
    return CheckoutView(provider=provider, order_id=order["provider_order_id"] if order else None,
                        public_key=key, amount_paise=booking["amount_paise"], awaiting_capture=awaiting)


@router.get("/driver/bookings/{booking_id}/checkout")
def checkout_configuration(booking_id: UUID, driver: Driver, db: Db) -> CheckoutView:
    booking = driver_booking(db, driver["id"], booking_id)
    order = db.execute("SELECT * FROM gateway_orders WHERE booking_id = %s", (booking_id,)).fetchone()
    try:
        return checkout_view(db, booking, order)
    except GatewayError as error:
        raise gateway_unavailable(error) from error


@router.post("/driver/bookings/{booking_id}/checkout")
def create_checkout(booking_id: UUID, driver: Driver, db: Db) -> CheckoutView:
    booking = driver_booking(db, driver["id"], booking_id, lock=True)
    held_booking(db, booking)
    order = checkout_order(db, booking)
    # Persist the receipt before calling the provider so a retry can recover the same order.
    db.commit()
    if order["provider"] == "razorpay_test" and not order["provider_order_id"]:
        booking = driver_booking(db, driver["id"], booking_id, lock=True)
        held_booking(db, booking)
        order = db.execute("SELECT * FROM gateway_orders WHERE booking_id = %s FOR UPDATE", (booking_id,)).fetchone()
        if not order["provider_order_id"]:
            try:
                if order["amount_paise"] < 100:
                    raise GatewayError("Razorpay test checkout requires a minimum of ₹1.")
                created = RazorpayClient(test_credentials("RAZORPAY_TEST")).order(str(booking_id), order["amount_paise"])
                if (created.get("receipt") != str(booking_id) or created.get("amount") != order["amount_paise"]
                        or created.get("currency") != "INR" or not isinstance(created.get("id"), str)
                        or not created["id"].startswith("order_")):
                    raise GatewayError("The test gateway order did not match this reservation.")
                order = db.execute("""
                    UPDATE gateway_orders SET provider_order_id = %s, next_check_at = now() + interval '30 seconds'
                    WHERE booking_id = %s RETURNING *
                """, (created["id"], booking_id)).fetchone()
            except GatewayError as error:
                raise gateway_unavailable(error) from error
        db.commit()
    try:
        return checkout_view(db, booking, order)
    except GatewayError as error:
        raise gateway_unavailable(error) from error


@router.post("/driver/bookings/{booking_id}/checkout/verify")
def verify_checkout(booking_id: UUID, payload: CheckoutConfirmation, driver: Driver, db: Db) -> BookingView:
    driver_booking(db, driver["id"], booking_id)
    order = db.execute("SELECT * FROM gateway_orders WHERE booking_id = %s AND provider = 'razorpay_test'",
                       (booking_id,)).fetchone()
    if not order or order["provider_order_id"] != payload.order_id:
        raise HTTPException(422, "Payment order does not match this booking.")
    try:
        config = test_credentials("RAZORPAY_TEST")
        data = f"{order['provider_order_id']}|{payload.payment_id}".encode()
        if not signature_matches(config.key_secret.encode(), data, payload.signature.get_secret_value()):
            raise HTTPException(401, "Invalid checkout payment signature.")
        entity = PaymentEntity.model_validate(RazorpayClient(config).payment(payload.payment_id))
        if entity.order_id != order["provider_order_id"] or entity.id != payload.payment_id:
            raise HTTPException(422, "The gateway payment does not match the reservation.")
    except (GatewayError, ValidationError) as error:
        raise HTTPException(503, "The payment is awaiting gateway reconciliation.") from error
    reconcile_entity(db, "razorpay_test", entity)
    booking = driver_booking(db, driver["id"], booking_id)
    db.commit()
    return booking_view(booking)


@router.post("/driver/bookings/{booking_id}/test-payment")
def pay_booking(booking_id: UUID, payload: TestPaymentInput, driver: Driver, db: Db) -> TestPaymentView:
    require_development()
    booking = driver_booking(db, driver["id"], booking_id, lock=True)
    attempt = db.execute("SELECT status FROM payment_attempts WHERE booking_id = %s AND request_id = %s",
                         (booking_id, payload.request_id)).fetchone()
    if attempt is not None:
        return TestPaymentView(attempt_status=attempt["status"], booking=booking_view(booking))
    if booking["confirmed_at"] is not None:
        return TestPaymentView(attempt_status="captured", booking=booking_view(booking))
    held_booking(db, booking)
    order = checkout_order(db, booking, local_only=True)
    reference = f"pay_local_{booking_id.hex}_{payload.request_id.hex}"
    prior = db.execute("SELECT * FROM gateway_payments WHERE provider = 'local_test' AND provider_reference = %s", (reference,)).fetchone()
    if prior and prior["status"] == "authorized":
        return TestPaymentView(attempt_status="authorized", booking=booking_view(booking))
    if db.execute("SELECT 1 FROM gateway_payments WHERE booking_id = %s AND status = 'authorized'", (booking_id,)).fetchone():
        return TestPaymentView(attempt_status="authorized", booking=booking_view(booking))
    status = {"success": "captured", "decline": "failed", "delay": "authorized"}[payload.result]
    local_event(db, f"payment.{status}", "payment", {"id": reference, "order_id": order["provider_order_id"],
                "amount": booking["amount_paise"], "currency": "INR", "status": status, "request_id": str(payload.request_id)})
    if status == "authorized":
        db.execute("UPDATE gateway_payments SET local_capture_at = now() + interval '20 seconds' WHERE provider_reference = %s",
                   (reference,))
    booking = driver_booking(db, driver["id"], booking_id)
    db.commit()
    return TestPaymentView(attempt_status="declined" if status == "failed" else status, booking=booking_view(booking))


@router.post("/payments/webhooks/{gateway}")
async def gateway_webhook(gateway: str, request: Request, db: Db,
                          event_id: Annotated[str, Header(alias="X-Razorpay-Event-Id")] = "",
                          webhook_signature: Annotated[str, Header(alias="X-Razorpay-Signature")] = "") -> dict[str, str]:
    provider: GatewayProvider
    try:
        if gateway == "razorpay":
            provider = "razorpay_test"
            secret = test_credentials("RAZORPAY_TEST").webhook_secret.encode()
        elif gateway == "razorpayx":
            provider = "razorpayx_test"
            secret = test_credentials("RAZORPAYX_TEST").webhook_secret.encode()
        elif gateway == "local" and getenv("APP_ENV") == "development" and getenv("LOCAL_PAYMENT_WEBHOOK_SECRET"):
            provider = "local_test"
            secret = getenv("LOCAL_PAYMENT_WEBHOOK_SECRET").encode()
        else:
            raise HTTPException(404, "Gateway endpoint unavailable.")
    except GatewayError as error:
        raise HTTPException(503, "Gateway webhook is not configured.") from error
    raw = await request.body()
    if len(raw) > 256 * 1024:
        raise HTTPException(413, "Gateway event is too large.")
    outcome = ingest_event(db, provider, raw, event_id, webhook_signature, secret)
    db.commit()
    return {"outcome": outcome}


@router.get("/admin/payments/gateway")
def gateway_overview(_: Admin, db: Db) -> GatewayOverview:
    try:
        checkout = checkout_provider()
    except GatewayError:
        checkout = "unavailable"
    try:
        payouts = payout_provider()
    except GatewayError:
        payouts = "unavailable"
    counters = db.execute("""
        SELECT (SELECT count(*) FROM gateway_payments WHERE status = 'authorized') AS waiting_captures,
               (SELECT count(*) FROM gateway_refunds WHERE status IN ('queued','processing')) AS pending_refunds,
               (SELECT count(*) FROM gateway_refunds WHERE status = 'failed') AS failed_refunds,
               (SELECT count(*) FROM withdrawals WHERE payout_status IN ('queued','processing')) AS pending_payouts
    """).fetchone()
    events = db.execute("""
        SELECT provider, event_type, entity_reference, outcome, received_at FROM gateway_events
        ORDER BY received_at DESC, event_id DESC LIMIT 25
    """).fetchall()
    return GatewayOverview(checkout_provider=checkout, payout_provider=payouts, **counters, events=events)
