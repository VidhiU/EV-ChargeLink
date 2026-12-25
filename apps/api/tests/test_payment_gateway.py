import json
import os
import secrets
import socket
import subprocess
import sys
import time
import unittest
from datetime import UTC, datetime, timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen
from uuid import UUID, uuid4
from unittest.mock import patch
from zoneinfo import ZoneInfo

import psycopg
from fastapi import HTTPException
from psycopg import sql

from app.database import connect
from app.migrate import migrate
from app.operations import WithdrawalDecision, complete_bookings, decide_withdrawal
from app.payment_exceptions import recheck_payment_exception
from app.payment_gateway import GatewayError, RazorpayClient, RazorpayConfig, signature, test_credentials
from app.payment_worker import capture_local_payment, reconcile_payment_order, reconcile_payout, reconcile_refund
from app.payments import CheckoutConfirmation, create_checkout, verify_checkout
from app.seed import demo_id, seed


class PaymentGatewayTests(unittest.TestCase):
    def call(self, path, token=None, payload=None, *, expected=200, method=None, headers=None, raw=None):
        request_headers = {"Authorization": f"Bearer {token}"} if token else {}
        request_headers.update(headers or {})
        if payload is not None or raw is not None:
            request_headers["Content-Type"] = "application/json"
        request = Request(self.url + path, headers=request_headers, method=method,
                          data=raw if raw is not None else json.dumps(payload).encode() if payload is not None else None)
        try:
            response = urlopen(request, timeout=10)
        except HTTPError as error:
            response = error
        with response:
            self.assertEqual(response.status, expected, f"Unexpected status for {path}")
            body = response.read()
            return json.loads(body) if body else None

    def webhook(self, event, entity_name, entity, event_id, *, gateway="local", secret=None, expected=200):
        raw = json.dumps({"event": event, "payload": {entity_name: {"entity": entity}}}, separators=(",", ":")).encode()
        key = secret if secret is not None else self.local_secret
        return self.call(f"/payments/webhooks/{gateway}", raw=raw, expected=expected, headers={
            "X-Razorpay-Event-Id": event_id, "X-Razorpay-Signature": signature(key, raw),
        })

    def test_payment_workflows(self):
        if os.getenv("APP_ENV") != "development":
            self.skipTest("Run against the local development database server.")
        original = os.environ["DATABASE_URL"]
        database = f"chargelink_gateway_test_{uuid4().hex[:12]}"
        self.local_secret = secrets.token_hex(32).encode()
        with psycopg.connect(original, autocommit=True) as manager:
            manager.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
            try:
                config = {"DATABASE_URL": urlunsplit(urlsplit(original)._replace(path=f"/{database}")),
                          "JWT_SECRET": secrets.token_hex(32), "PAYMENT_PROVIDER": "local_test", "PAYOUT_PROVIDER": "local_test",
                          "LOCAL_PAYMENT_WEBHOOK_SECRET": self.local_secret.decode(), "RAZORPAY_TEST_KEY_ID": "rzp_test_fixture",
                          "RAZORPAY_TEST_KEY_SECRET": "synthetic-payment-key", "RAZORPAY_TEST_WEBHOOK_SECRET": "synthetic-payment-webhook",
                          "RAZORPAYX_TEST_KEY_ID": "rzp_test_fixture_x", "RAZORPAYX_TEST_KEY_SECRET": "synthetic-payout-key",
                          "RAZORPAYX_TEST_WEBHOOK_SECRET": "synthetic-payout-webhook", "RAZORPAYX_TEST_ACCOUNT_NUMBER": "synthetic-account",
                          "RAZORPAYX_TEST_FUND_ACCOUNTS": '{"demo_wallet":"fa_fixture_wallet","demo_bank":"fa_fixture_bank"}'}
                with patch.dict(os.environ, config):
                    migrate()
                    seed()
                    with socket.socket() as sock:
                        sock.bind(("127.0.0.1", 0))
                        port = sock.getsockname()[1]
                    self.url = f"http://127.0.0.1:{port}/api/v1"
                    with subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                                           "--port", str(port), "--no-access-log"], stdout=subprocess.DEVNULL) as server:
                        try:
                            for _ in range(60):
                                try:
                                    with urlopen(f"http://127.0.0.1:{port}/health", timeout=1):
                                        break
                                except URLError:
                                    time.sleep(0.1)
                            else:
                                self.fail("Isolated gateway API did not start.")
                            self.check_workflows()
                        finally:
                            server.terminate()
                            server.wait(timeout=15)
            finally:
                manager.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(database)))

    def check_workflows(self):
        tokens = {role: self.call("/auth/password", payload={"role": role, "email": f"{role}@chargelink.test",
                                                           "password": f"{role}-demo-only"})["token"]
                  for role in ("driver", "operator", "admin")}
        driver, operator, admin = (tokens[role] for role in ("driver", "operator", "admin"))
        exceptions = "/admin/payments/exceptions"
        self.call(exceptions, expected=401)
        self.call(exceptions, operator, expected=403)
        self.call(exceptions + "?cursor=invalid", admin, expected=422)
        charger = str(demo_id("charger"))
        vehicle = str(demo_id("vehicle"))
        day = datetime.now(ZoneInfo("Asia/Kolkata")).date() + timedelta(days=1)
        slots = self.call(f"/driver/chargers/{charger}/slots?day={day}", driver)

        def hold(index, token=driver, vehicle_id=vehicle):
            return self.call("/driver/bookings", token, {"charger_id": charger, "vehicle_id": vehicle_id,
                "starts_at": slots[index]["starts_at"], "request_id": str(uuid4())}, expected=201)["id"]

        def pay(booking, result="success", request_id=None):
            return self.call(f"/driver/bookings/{booking}/test-payment", driver,
                             {"result": result, "request_id": request_id or str(uuid4())})

        first = hold(0)
        order = self.call(f"/driver/bookings/{first}/checkout", driver, method="POST")
        self.assertEqual(order["provider"], "local_test")
        self.assertEqual(order["order_id"], self.call(f"/driver/bookings/{first}/checkout", driver, method="POST")["order_id"])
        self.call(f"/driver/bookings/{first}/checkout", operator, method="POST", expected=403)
        self.assertEqual(pay(first, "decline")["attempt_status"], "declined")
        request_id = str(uuid4())
        self.assertEqual(pay(first, request_id=request_id)["booking"]["status"], "confirmed")
        self.assertEqual(pay(first, request_id=request_id)["attempt_status"], "captured")
        detail = self.call(f"/driver/bookings/{first}", driver)
        entity = {"id": detail["gateway_payment_reference"], "order_id": order["order_id"], "amount": detail["amount_paise"],
                  "currency": "INR", "status": "authorized"}
        self.assertEqual(self.webhook("payment.authorized", "payment", entity, "late-auth")["outcome"], "already_recorded")
        self.assertEqual(self.webhook("payment.authorized", "payment", entity, "late-auth")["outcome"], "duplicate")
        self.webhook("payment.authorized", "payment", {**entity, "amount": 1}, "late-auth", expected=409)
        self.webhook("payment.authorized", "payment", entity, "bad-sig", secret=b"wrong-secret", expected=401)
        self.call(f"/operator/bookings/{first}/cancel", operator, {"category": "charger_fault", "reason": "Synthetic fault"}, expected=204)
        refund = self.call(f"/driver/bookings/{first}", driver)
        self.assertEqual((refund["refund_status"], refund["refund_paise"]), ("processed", detail["amount_paise"]))
        self.assertTrue(refund["gateway_refund_reference"])
        self.call(f"/operator/bookings/{first}/cancel", operator, {"category": "charger_fault", "reason": "Retry"}, expected=204)
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM gateway_refunds r JOIN gateway_payments p ON p.id = r.payment_id WHERE p.booking_id = %s", (first,)).fetchone()["n"], 1)

        # The signed delayed capture arrives after another driver has acquired the slot.
        delayed = hold(1)
        self.assertEqual(pay(delayed, "delay")["attempt_status"], "authorized")
        self.assertTrue(self.call(f"/driver/bookings/{delayed}/checkout", driver)["awaiting_capture"])
        other = self.call("/auth/driver/signup", payload={"display_name": "Gateway Test Driver", "email": "gateway-test@example.test",
                                                          "password": "synthetic-password-only"}, expected=201)["token"]
        other_vehicle = self.call("/driver/vehicles", other, {"make": "Sample", "model": "EV", "registration_number": "GW-TEST",
            "connector_type": "CCS2", "battery_kwh": 40, "is_default": True}, expected=201)["id"]
        self.call(f"/driver/bookings/{delayed}/checkout", other, expected=404)
        with connect() as db:
            db.execute("UPDATE bookings SET hold_expires_at = now() - interval '1 second' WHERE id = %s", (delayed,))
            db.execute("UPDATE gateway_payments SET local_capture_at = now() WHERE booking_id = %s", (delayed,))
        replacement = hold(1, other, other_vehicle)
        with connect() as db:
            capture_local_payment(db)
        expired = self.call(f"/driver/bookings/{delayed}", driver)
        self.assertEqual(expired["status"], "expired")
        self.assertEqual(expired["extra_refunds"][0]["status"], "processed")
        self.assertEqual(self.call(f"/driver/bookings/{replacement}", other)["status"], "pending_payment")
        entries = self.call("/driver/payments/activity", driver)["entries"]
        self.assertCountEqual([entry["kind"] for entry in entries if entry["booking_id"] == delayed], ["payment", "refund"])

        mismatch = hold(5)
        mismatch_order = self.call(f"/driver/bookings/{mismatch}/checkout", driver, method="POST")
        unexpected_amount = mismatch_order["amount_paise"] + 100
        self.assertEqual(self.webhook("payment.captured", "payment", {"id": "pay_local_mismatch_fixture",
            "order_id": mismatch_order["order_id"], "amount": unexpected_amount, "currency": "INR", "status": "captured"},
            "amount-mismatch")["outcome"], "refund_requested")
        mismatch_detail = self.call(f"/driver/bookings/{mismatch}", driver)
        self.assertEqual(mismatch_detail["status"], "pending_payment")
        self.assertEqual(mismatch_detail["extra_refunds"][0]["amount_paise"], unexpected_amount)
        self.assertEqual(mismatch_detail["extra_refunds"][0]["status"], "processed")

        # Mock only the external Razorpay HTTP response. The real order / signature / state logic runs.
        external = hold(2)
        external_order = {"id": "order_synthetic_fixture", "receipt": external, "amount": detail["amount_paise"], "currency": "INR"}
        driver_row = {"id": demo_id("driver"), "role": "driver"}
        with patch.dict(os.environ, {"PAYMENT_PROVIDER": "razorpay_test"}), patch.object(RazorpayClient, "order", return_value=external_order):
            with connect() as db:
                self.assertEqual(create_checkout(UUID(external), driver_row, db).order_id, external_order["id"])
        self.call(f"/driver/bookings/{external}/test-payment", driver, {"result": "success", "request_id": str(uuid4())}, expected=409)
        external_payment = {"id": "pay_synthetic_fixture", "order_id": external_order["id"], "amount": external_order["amount"],
                            "currency": "INR", "status": "authorized"}
        signed = signature(b"synthetic-payment-key", f"{external_order['id']}|{external_payment['id']}".encode())
        payload = CheckoutConfirmation(order_id=external_order["id"], payment_id=external_payment["id"], signature=signed)
        with patch.object(RazorpayClient, "payment", return_value=external_payment) as fetch_payment:
            with connect() as db:
                with self.assertRaises(HTTPException):
                    verify_checkout(UUID(external), payload.model_copy(update={"signature": CheckoutConfirmation(order_id=payload.order_id,
                                    payment_id=payload.payment_id, signature="bad").signature}), driver_row, db)
                fetch_payment.assert_not_called()
                self.assertEqual(verify_checkout(UUID(external), payload, driver_row, db).status, "pending_payment")
        with connect() as db:
            db.execute("UPDATE gateway_orders SET next_check_at = now() WHERE booking_id = %s", (external,))
        with patch.object(RazorpayClient, "order_payments", return_value=[{**external_payment, "status": "captured"}]):
            with connect() as db:
                reconcile_payment_order(db)
        self.assertEqual(self.call(f"/driver/bookings/{external}", driver)["status"], "confirmed")
        self.assertEqual(self.webhook("payment.captured", "payment", {**external_payment, "status": "captured"}, "provider-capture",
                         gateway="razorpay", secret=b"synthetic-payment-webhook")["outcome"], "already_recorded")
        self.call(f"/operator/bookings/{external}/cancel", operator, {"category": "other", "reason": "Provider refund fixture"}, expected=204)
        self.assertEqual(self.call(f"/driver/bookings/{external}", driver)["refund_status"], "pending")
        with connect() as db:
            refund_id = str(db.execute("SELECT gateway_refund_id FROM booking_refunds WHERE booking_id = %s", (external,)).fetchone()["gateway_refund_id"])
        provider_refund = {"id": "rfnd_synthetic_fixture", "payment_id": external_payment["id"], "amount": external_order["amount"],
                           "currency": "INR", "status": "pending", "receipt": refund_id}
        with patch.object(RazorpayClient, "refund", return_value=provider_refund):
            with connect() as db:
                reconcile_refund(db)
        self.assertEqual(self.call(f"/driver/bookings/{external}", driver)["refund_status"], "pending")
        self.webhook("refund.failed", "refund", {**provider_refund, "status": "failed"}, "provider-refund-failed",
                     gateway="razorpay", secret=b"synthetic-payment-webhook")
        refund_case = f"{exceptions}/refund/{refund_id}"
        self.assertEqual(self.call(f"/driver/bookings/{external}", driver)["refund_status"], "failed")
        self.assertIn(refund_case, {item["link"] for item in self.call("/notifications", admin)})
        rows = self.call(exceptions + "?kind=refund&q=" + external, admin)["cases"]
        self.assertEqual([row["id"] for row in rows], [refund_id])
        self.call(refund_case, driver, expected=403)
        self.call(refund_case + "/recheck", operator, method="POST", expected=403)
        detail = self.call(refund_case, admin)
        self.assertEqual((detail["status"], detail["booking_id"], detail["can_recheck"]), ("failed", external, True))
        self.assertTrue(any(event["action"] == "refund.failed" for event in detail["activity"]))
        with patch.object(RazorpayClient, "request", return_value={**provider_refund, "amount": 1}) as request:
            with connect() as db, self.assertRaises(HTTPException) as rejected:
                recheck_payment_exception("refund", UUID(refund_id), {"id": demo_id("admin")}, db)
            self.assertEqual(rejected.exception.status_code, 503)
            request.assert_called_once_with("GET", f"/payments/{external_payment['id']}/refunds/{provider_refund['id']}")
        self.assertEqual(self.call(refund_case, admin)["status"], "failed")
        with patch.object(RazorpayClient, "request", return_value={**provider_refund, "status": "processed"}) as request:
            with connect() as db:
                result = recheck_payment_exception("refund", UUID(refund_id), {"id": demo_id("admin")}, db)
            self.assertEqual(result.provider_status, "processed")
            request.assert_called_once_with("GET", f"/payments/{external_payment['id']}/refunds/{provider_refund['id']}")
        resolved = self.call(refund_case, admin)
        self.assertFalse(resolved["is_open"])
        self.assertEqual(resolved["status"], "processed")
        self.assertEqual({event["outcome"] for event in resolved["activity"] if event["source"] == "admin"}, {"check_failed", "processed"})
        self.assertEqual(self.call(exceptions + "?kind=refund", admin)["cases"], [])
        self.webhook("refund.processed", "refund", {**provider_refund, "status": "processed"}, "provider-refund",
                     gateway="razorpay", secret=b"synthetic-payment-webhook")
        self.assertEqual(self.call(f"/driver/bookings/{external}", driver)["refund_status"], "processed")

        complaint_booking = hold(4)
        with connect() as db:
            db.execute("""
                INSERT INTO gateway_orders (booking_id, provider, provider_order_id, amount_paise)
                SELECT id, 'razorpay_test', 'order_complaint_fixture', amount_paise FROM bookings WHERE id = %s
            """, (complaint_booking,))
        complaint_payment = {**external_payment, "id": "pay_complaint_fixture", "order_id": "order_complaint_fixture", "status": "captured"}
        self.webhook("payment.captured", "payment", complaint_payment, "complaint-capture", gateway="razorpay", secret=b"synthetic-payment-webhook")
        with connect() as db:
            db.execute("UPDATE booking_slots SET starts_at = now() - interval '2 hours' WHERE id = (SELECT slot_id FROM bookings WHERE id = %s)",
                       (complaint_booking,))
            db.execute("UPDATE bookings SET release_eligible_at = now() + interval '4 hours' WHERE id = %s", (complaint_booking,))
        complaint = self.call(f"/driver/bookings/{complaint_booking}/complaint", driver,
                              {"category": "charger_fault", "description": "Synthetic fault"}, expected=201)["id"]
        self.call(f"/complaints/{complaint}/decision", operator, {"action": "resolve"}, expected=204)
        self.assertEqual(self.call(f"/driver/bookings/{complaint_booking}", driver)["status"], "confirmed")
        with connect() as db:
            db.execute("UPDATE bookings SET release_eligible_at = now() - interval '1 second' WHERE id = %s", (complaint_booking,))
            complete_bookings(db)
            complaint_refund_id = str(db.execute("SELECT gateway_refund_id FROM booking_refunds WHERE booking_id = %s",
                                                 (complaint_booking,)).fetchone()["gateway_refund_id"])
        self.assertEqual(self.call(f"/driver/bookings/{complaint_booking}", driver)["status"], "confirmed")
        self.webhook("refund.processed", "refund", {**provider_refund, "id": "rfnd_complaint_fixture", "payment_id": complaint_payment["id"],
                     "receipt": complaint_refund_id, "status": "processed"}, "complaint-refund", gateway="razorpay", secret=b"synthetic-payment-webhook")
        self.assertEqual(self.call(f"/driver/bookings/{complaint_booking}", driver)["status"], "completed")

        # Local payout and optional RazorpayX payout reserve the wallet until processing succeeds.
        settled = hold(3)
        pay(settled)
        with connect() as db:
            db.execute("UPDATE bookings SET release_eligible_at = now() - interval '1 second' WHERE id = %s", (settled,))
            complete_bookings(db)
        balance = self.call("/operator/wallet", operator)["redeemable_paise"]
        amount = 10000
        request = self.call("/operator/withdrawals", operator, {"amount_paise": amount}, expected=201)["id"]
        self.call(f"/admin/withdrawals/{request}", admin, {"action": "paid", "reason": "Local payout"}, expected=204)
        self.assertEqual(self.call(f"/admin/withdrawals/{request}", admin)["withdrawal"]["status"], "paid")
        self.assertEqual(self.call("/operator/wallet", operator)["redeemable_paise"], balance - amount)
        external_request = self.call("/operator/withdrawals", operator, {"amount_paise": amount}, expected=201)["id"]
        with patch.dict(os.environ, {"PAYOUT_PROVIDER": "razorpayx_test"}):
            with connect() as db:
                decide_withdrawal(UUID(external_request), WithdrawalDecision(action="paid", reason="Provider test payout"),
                                  {"id": demo_id("admin")}, db)
        queued = self.call(f"/admin/withdrawals/{external_request}", admin)["withdrawal"]
        self.assertEqual((queued["status"], queued["payout_status"]), ("requested", "queued"))
        self.call(f"/admin/withdrawals/{external_request}", admin, {"action": "rejected", "reason": "Duplicate decision"}, expected=409)
        payout_case = f"{exceptions}/payout/{external_request}"
        self.assertEqual(self.call(exceptions + "?kind=payout", admin)["cases"], [])
        with connect() as db:
            db.execute("UPDATE withdrawals SET payout_attempts = 3 WHERE id = %s", (external_request,))
        aged_queue = self.call(exceptions + "?kind=payout", admin)["cases"]
        self.assertEqual([row["id"] for row in aged_queue], [external_request])
        self.assertFalse(self.call(payout_case, admin)["can_recheck"])
        self.call(payout_case + "/recheck", admin, method="POST", expected=409)
        provider_payout = {"id": "pout_synthetic_fixture", "amount": amount, "currency": "INR", "status": "processing",
                           "reference_id": external_request, "fund_account_id": "fa_fixture_wallet"}
        with patch.object(RazorpayClient, "payout", return_value=provider_payout):
            with connect() as db:
                reconcile_payout(db)
        self.assertEqual(self.call(f"/admin/withdrawals/{external_request}", admin)["withdrawal"]["status"], "requested")
        with connect() as db:
            db.execute("UPDATE withdrawals SET payout_attempts = 0, decided_at = now() - interval '16 minutes' WHERE id = %s",
                       (external_request,))
        payout_detail = self.call(payout_case, admin)
        self.assertTrue(payout_detail["can_recheck"])
        self.assertEqual(payout_detail["status"], "processing")
        self.assertNotIn("fund_account_id", payout_detail)
        self.assertNotIn("payout_account_number", payout_detail)
        with patch.object(RazorpayClient, "request", return_value={**provider_payout, "status": "processed"}) as request:
            with connect() as db:
                result = recheck_payment_exception("payout", UUID(external_request), {"id": demo_id("admin")}, db)
            self.assertEqual(result.provider_status, "processed")
            request.assert_called_once_with("GET", f"/payouts/{provider_payout['id']}")
        self.assertEqual(self.call(exceptions + "?kind=payout", admin)["cases"], [])
        self.assertEqual(self.call(payout_case, admin)["status"], "processed")
        self.call(payout_case + "/recheck", admin, method="POST", expected=409)
        self.webhook("payout.processed", "payout", {**provider_payout, "status": "processed"}, "payout-processed",
                     gateway="razorpayx", secret=b"synthetic-payout-webhook")
        self.assertEqual(self.call(f"/admin/withdrawals/{external_request}", admin)["withdrawal"]["status"], "paid")
        self.webhook("payout.reversed", "payout", {**provider_payout, "status": "reversed"}, "payout-reversed",
                     gateway="razorpayx", secret=b"synthetic-payout-webhook")
        self.assertEqual(self.call("/operator/wallet", operator)["redeemable_paise"], balance - amount)
        overview = self.call("/admin/payments/gateway", admin)
        self.assertEqual(overview["pending_refunds"], 0)
        self.assertTrue(any(event["event_type"] == "payout.reversed" for event in overview["events"]))
        self.call("/admin/payments/gateway", driver, expected=403)

    def test_gateway_client_test_keys_and_idempotency(self):
        with patch.dict(os.environ, {"RAZORPAY_TEST_KEY_ID": "rzp_live_fixture", "RAZORPAY_TEST_KEY_SECRET": "fixture",
                                     "RAZORPAY_TEST_WEBHOOK_SECRET": "fixture"}):
            with self.assertRaises(GatewayError):
                test_credentials("RAZORPAY_TEST")
        client = RazorpayClient(RazorpayConfig("rzp_test_fixture", "fixture", "fixture"))
        with patch.object(client, "request", side_effect=[{"items": []}, {"id": "order_fixture"}]) as request:
            client.order("receipt-test", 100)
            self.assertEqual(request.call_args_list[1].kwargs["data"]["receipt"], "receipt-test")
        with patch.object(client, "request", return_value={"id": "pout_fixture"}) as request:
            client.payout("test-request", 100, "dummy", "fa_dummy", None)
            self.assertEqual(request.call_args.kwargs["idempotency"], {"X-Payout-Idempotency": "test-request"})
        with patch.object(client, "request", side_effect=[{"items": []}, {"id": "rfnd_fixture"}]) as request:
            client.refund("pay_fixture", "test-refund", 100, None)
            self.assertEqual(request.call_args.kwargs["idempotency"], {"X-Refund-Idempotency": "test-refund"})


if __name__ == "__main__":
    unittest.main()
