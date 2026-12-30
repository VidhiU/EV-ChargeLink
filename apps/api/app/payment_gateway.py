"""Test-only gateway configuration and the Razorpay HTTP client."""

import hmac
import json
from dataclasses import dataclass, field
from functools import lru_cache
from os import getenv
from secrets import token_bytes
from typing import Literal
from urllib.parse import quote

import requests


PaymentProvider = Literal["local_test", "razorpay_test"]
PayoutProvider = Literal["local_test", "razorpayx_test"]
GatewayProvider = Literal["local_test", "razorpay_test", "razorpayx_test"]


class GatewayError(Exception):
    pass


@dataclass(frozen=True)
class RazorpayConfig:
    key_id: str
    key_secret: str = field(repr=False)
    webhook_secret: str = field(repr=False)


@dataclass(frozen=True)
class PayoutConfig:
    credentials: RazorpayConfig
    account_number: str = field(repr=False)
    fund_accounts: dict[str, str] = field(repr=False)


def test_credentials(prefix: str) -> RazorpayConfig:
    key_id = getenv(f"{prefix}_KEY_ID", "").strip()
    key_secret = getenv(f"{prefix}_KEY_SECRET", "").strip()
    webhook_secret = getenv(f"{prefix}_WEBHOOK_SECRET", "").strip()
    if not key_id.startswith("rzp_test_") or not key_secret or not webhook_secret:
        raise GatewayError("Configure Razorpay test credentials and a webhook secret.")
    return RazorpayConfig(key_id, key_secret, webhook_secret)


def checkout_provider() -> PaymentProvider:
    mode = getenv("PAYMENT_PROVIDER", "local_test") or "local_test"
    if mode == "local_test" and getenv("APP_ENV") == "development":
        return "local_test"
    if mode == "razorpay_test":
        test_credentials("RAZORPAY_TEST")
        return "razorpay_test"
    raise GatewayError("Payment testing is unavailable.")


def payout_provider() -> PayoutProvider:
    mode = getenv("PAYOUT_PROVIDER", "local_test") or "local_test"
    if mode == "local_test" and getenv("APP_ENV") == "development":
        return "local_test"
    if mode == "razorpayx_test":
        payout_config()
        return "razorpayx_test"
    raise GatewayError("Payout testing is unavailable.")


def payout_config() -> PayoutConfig:
    credentials = test_credentials("RAZORPAYX_TEST")
    account = getenv("RAZORPAYX_TEST_ACCOUNT_NUMBER", "").strip()
    try:
        funds = json.loads(getenv("RAZORPAYX_TEST_FUND_ACCOUNTS", "") or "{}")
    except ValueError as error:
        raise GatewayError("Configure RazorpayX test fund accounts.") from error
    if not account or not isinstance(funds, dict) or not all(
        isinstance(funds.get(destination), str) and funds[destination].startswith("fa_")
        for destination in ("demo_wallet", "demo_bank")
    ):
        raise GatewayError("Configure RazorpayX test account and dummy fund accounts.")
    return PayoutConfig(credentials, account, funds)


@lru_cache(maxsize=1)
def local_signing_key() -> bytes:
    return getenv("LOCAL_PAYMENT_WEBHOOK_SECRET", "").encode() or token_bytes(32)


def signature(secret: bytes, raw: bytes) -> str:
    return hmac.digest(secret, raw, "sha256").hex()


def signature_matches(secret: bytes, raw: bytes, received: str) -> bool:
    return len(received) == 64 and received.isascii() and hmac.compare_digest(signature(secret, raw), received.lower())


class RazorpayClient:
    def __init__(self, config: RazorpayConfig):
        self.config = config

    def request(self, method: str, path: str, *, data: dict | None = None,
                params: dict | None = None, idempotency: dict | None = None) -> dict:
        try:
            response = requests.request(method, "https://api.razorpay.com/v1" + path,
                                        auth=(self.config.key_id, self.config.key_secret), json=data, params=params,
                                        headers=idempotency, timeout=(3, 10), allow_redirects=False)
            response.raise_for_status()
            result = response.json()
            if not isinstance(result, dict):
                raise ValueError("Invalid gateway response")
            return result
        except (requests.RequestException, ValueError) as error:
            raise GatewayError("The test gateway could not complete the request. Reconciliation will retry if needed.") from error

    def order(self, receipt: str, amount: int) -> dict:
        # Look up the same receipt first to recover from a response lost after order creation.
        received = self.request("GET", "/orders", params={"receipt": receipt, "count": 10})
        matching = [item for item in self.items(received) if item.get("receipt") == receipt]
        if len(matching) > 1:
            raise GatewayError("Multiple test orders use this receipt. Review the gateway before proceeding.")
        return matching[0] if matching else self.request("POST", "/orders", data={
            "amount": amount, "currency": "INR", "receipt": receipt, "partial_payment": False,
        })

    def payment(self, payment_id: str) -> dict:
        return self.request("GET", f"/payments/{quote(payment_id, safe='')}")

    def order_payments(self, order_id: str) -> list[dict]:
        return self.items(self.request("GET", f"/orders/{quote(order_id, safe='')}/payments"))

    @staticmethod
    def items(result: dict) -> list[dict]:
        items = result.get("items")
        if not isinstance(items, list) or any(not isinstance(row, dict) for row in items):
            raise GatewayError("The test gateway returned an invalid list.")
        return items

    def collection(self, path: str) -> list[dict]:
        records = []
        for skip in range(0, 1000, 100):
            page = self.items(self.request("GET", path, params={"count": 100, "skip": skip}))
            records.extend(page)
            if len(page) < 100:
                return records
        raise GatewayError("The test gateway returned too many records for automatic reconciliation.")

    def fetch_refund(self, payment_id: str, provider_reference: str) -> dict:
        return self.request("GET", f"/payments/{quote(payment_id, safe='')}/refunds/{quote(provider_reference, safe='')}")

    def refund(self, payment_id: str, refund_id: str, amount: int, provider_reference: str | None) -> dict:
        if provider_reference:
            return self.fetch_refund(payment_id, provider_reference)
        records = self.collection(f"/payments/{quote(payment_id, safe='')}/refunds")
        matches = [item for item in records if item.get("receipt") == refund_id]
        if len(matches) > 1:
            raise GatewayError("Duplicate refund receipts require reconciliation.")
        if matches:
            return matches[0]
        outstanding = [item for item in records if item.get("status") in ("pending", "processed")]
        if len(outstanding) == 1 and outstanding[0].get("amount") == amount:
            return outstanding[0]
        if outstanding:
            raise GatewayError("Existing partial refunds require manual reconciliation.")
        return self.request("POST", f"/payments/{quote(payment_id, safe='')}/refund", data={
            "amount": amount, "receipt": refund_id, "speed": "normal",
        }, idempotency={"X-Refund-Idempotency": refund_id})

    def fetch_payout(self, provider_reference: str) -> dict:
        return self.request("GET", f"/payouts/{quote(provider_reference, safe='')}")

    def payout(self, request_id: str, amount: int, account: str, fund_account: str,
               provider_reference: str | None) -> dict:
        if provider_reference:
            return self.fetch_payout(provider_reference)
        return self.request("POST", "/payouts", data={"account_number": account, "fund_account_id": fund_account,
                            "amount": amount, "currency": "INR", "mode": "IMPS", "purpose": "payout",
                            "queue_if_low_balance": True, "reference_id": request_id, "narration": "ChargeLink payout"},
                            idempotency={"X-Payout-Idempotency": request_id})
