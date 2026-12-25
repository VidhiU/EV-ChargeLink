"""Durable payment reconciliation tasks run by the existing PostgreSQL worker."""

import logging

from pydantic import ValidationError

from app.database import Connection
from app.events import notify_admins
from app.payment_gateway import GatewayError, RazorpayClient, test_credentials
from app.payment_processing import PaymentEntity, PayoutEntity, RefundEntity, local_event, reconcile_entity


logger = logging.getLogger(__name__)


def capture_local_payment(db: Connection) -> None:
    row = db.execute("""
        SELECT p.*, o.provider_order_id FROM gateway_payments p JOIN gateway_orders o ON o.booking_id = p.booking_id
        JOIN bookings b ON b.id = p.booking_id
        WHERE p.provider = 'local_test' AND p.status = 'authorized' AND p.local_capture_at <= now()
        ORDER BY p.local_capture_at LIMIT 1 FOR UPDATE OF b SKIP LOCKED
    """).fetchone()
    if row is None:
        return
    local_event(db, "payment.captured", "payment", {"id": row["provider_reference"], "order_id": row["provider_order_id"],
                "amount": row["amount_paise"], "currency": "INR", "status": "captured"})


def reconcile_payment_order(db: Connection) -> None:
    row = db.execute("""
        SELECT o.* FROM gateway_orders o JOIN bookings b ON b.id = o.booking_id
        WHERE o.provider = 'razorpay_test' AND o.provider_order_id IS NOT NULL AND o.next_check_at <= now()
          AND b.hold_expires_at > now() - interval '24 hours'
          AND NOT EXISTS (SELECT 1 FROM gateway_payments p WHERE p.booking_id = o.booking_id AND p.status = 'captured')
        ORDER BY o.next_check_at LIMIT 1 FOR UPDATE OF b SKIP LOCKED
    """).fetchone()
    if row is None:
        return
    try:
        client = RazorpayClient(test_credentials("RAZORPAY_TEST"))
        for item in client.order_payments(row["provider_order_id"]):
            if item.get("status") not in ("authorized", "captured", "failed", "refunded"):
                continue
            entity = PaymentEntity.model_validate(item)
            if entity.order_id != row["provider_order_id"]:
                raise GatewayError("Mismatched order payment.")
            reconcile_entity(db, "razorpay_test", entity)
    except (GatewayError, ValidationError):
        logger.warning("Test payment order reconciliation will retry.")
    db.execute("UPDATE gateway_orders SET next_check_at = now() + interval '30 seconds' WHERE booking_id = %s",
               (row["booking_id"],))


def reconcile_refund(db: Connection) -> None:
    candidate = db.execute("""
        SELECT r.id FROM gateway_refunds r JOIN gateway_payments p ON p.id = r.payment_id
        JOIN bookings b ON b.id = p.booking_id
        WHERE p.provider = 'razorpay_test' AND r.status IN ('queued','processing') AND r.next_check_at <= now()
        ORDER BY r.next_check_at LIMIT 1 FOR UPDATE OF b SKIP LOCKED
    """).fetchone()
    if candidate is None:
        return
    row = db.execute("""
        SELECT r.*, p.provider_reference AS payment_reference FROM gateway_refunds r JOIN gateway_payments p ON p.id = r.payment_id
        WHERE r.id = %s FOR UPDATE OF r
    """, (candidate["id"],)).fetchone()
    if row["status"] not in ("queued", "processing"):
        return
    try:
        client = RazorpayClient(test_credentials("RAZORPAY_TEST"))
        entity = RefundEntity.model_validate(client.refund(row["payment_reference"], str(row["id"]), row["amount_paise"],
                                                           row["provider_reference"]))
        if entity.payment_id != row["payment_reference"] or entity.amount != row["amount_paise"]:
            raise GatewayError("Mismatched refund details.")
        # The API can recover a full refund that was already processed on the provider.
        db.execute("UPDATE gateway_refunds SET provider_reference = %s WHERE id = %s AND provider_reference IS NULL",
                   (entity.id, row["id"]))
        reconcile_entity(db, "razorpay_test", entity)
        db.execute("UPDATE gateway_refunds SET next_check_at = now() + interval '30 seconds' WHERE id = %s", (row["id"],))
    except (GatewayError, ValidationError):
        attempts = row["attempts"] + 1
        db.execute("UPDATE gateway_refunds SET attempts = %s, next_check_at = now() + %s * interval '1 second' WHERE id = %s",
                   (attempts, min(600, 30 * 2 ** min(attempts, 5)), row["id"]))
        if attempts == 3:
            notify_admins(db, f"refund:retry:{row['id']}", "A test gateway refund needs reconciliation.", "/admin/payments")
        logger.warning("Test gateway refund reconciliation will retry.")


def reconcile_payout(db: Connection) -> None:
    row = db.execute("""
        SELECT * FROM withdrawals WHERE payout_provider = 'razorpayx_test'
          AND (payout_status IN ('queued', 'processing') OR payout_status = 'processed' AND decided_at > now() - interval '7 days')
          AND payout_next_check_at <= now() ORDER BY payout_next_check_at LIMIT 1 FOR UPDATE SKIP LOCKED
    """).fetchone()
    if row is None:
        return
    try:
        client = RazorpayClient(test_credentials("RAZORPAYX_TEST"))
        entity = PayoutEntity.model_validate(client.payout(str(row["id"]), row["amount_paise"], row["payout_account_number"],
                                                         row["payout_fund_account_id"], row["payout_reference"]))
        if (entity.reference_id != str(row["id"]) or entity.amount != row["amount_paise"]
                or entity.fund_account_id != row["payout_fund_account_id"]):
            raise GatewayError("Mismatched payout details.")
        reconcile_entity(db, "razorpayx_test", entity)
        db.execute("UPDATE withdrawals SET payout_next_check_at = now() + interval '1 minute' WHERE id = %s", (row["id"],))
    except (GatewayError, ValidationError):
        attempts = row["payout_attempts"] + 1
        db.execute("""
            UPDATE withdrawals SET payout_attempts = %s, payout_next_check_at = now() + %s * interval '1 second'
            WHERE id = %s
        """, (attempts, min(600, 30 * 2 ** min(attempts, 5)), row["id"]))
        if attempts == 3:
            notify_admins(db, f"payout:retry:{row['id']}", "A test payout needs reconciliation.",
                          f"/admin/payments/exceptions/payout/{row['id']}")
        logger.warning("Test gateway payout reconciliation will retry.")
