import base64
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from os import getenv
from typing import Annotated
from urllib.parse import urlsplit
from uuid import uuid4

import requests
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, StringConstraints, field_validator
from pywebpush import WebPushException, webpush

from app.auth import Bearer, CurrentAccount, invalid_credentials, token_digest
from app.database import Connection, Db, Row


router = APIRouter(prefix="/notifications/push", tags=["web push"])
logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 4
DELIVERY_TTL = 300


def decode_base64(value: str) -> bytes:
    return base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)


def encode_base64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode().rstrip("=")


@dataclass(frozen=True)
class PushSettings:
    private_key: str
    public_key: str
    subject: str


def push_settings() -> PushSettings | None:
    private_key = getenv("WEB_PUSH_PRIVATE_KEY", "").strip()
    subject = getenv("WEB_PUSH_SUBJECT", "").strip()
    if not private_key or not subject:
        return None
    try:
        contact = urlsplit(subject)
        if not ((contact.scheme == "mailto" and "@" in contact.path) or (contact.scheme == "https" and contact.hostname)):
            return None
        key = serialization.load_der_private_key(decode_base64(private_key), password=None)
        if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(key.curve, ec.SECP256R1):
            return None
        public_key = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        return PushSettings(private_key=private_key, public_key=encode_base64(public_key), subject=subject)
    except (TypeError, ValueError, UnsupportedAlgorithm):
        return None


def valid_endpoint(endpoint: str) -> bool:
    try:
        parsed = urlsplit(endpoint)
        host = parsed.hostname or ""
        known_service = host in ("fcm.googleapis.com", "updates.push.services.mozilla.com") or host.endswith(
            (".push.apple.com", ".notify.windows.com"))
        return (parsed.scheme == "https" and known_service and parsed.port in (None, 443)
                and parsed.username is None and parsed.password is None and not parsed.fragment
                and len(parsed.path) > 1 and not any(character.isspace() for character in endpoint))
    except ValueError:
        return False


class PushEndpoint(BaseModel):
    endpoint: Annotated[str, StringConstraints(max_length=4096)]

    @field_validator("endpoint")
    @classmethod
    def supported_service(cls, endpoint: str) -> str:
        if not valid_endpoint(endpoint):
            raise ValueError("This browser's push service is unsupported.")
        return endpoint


class PushKeys(BaseModel):
    p256dh: Annotated[str, StringConstraints(max_length=100, pattern=r"^[A-Za-z0-9_-]+={0,2}$")]
    auth: Annotated[str, StringConstraints(max_length=32, pattern=r"^[A-Za-z0-9_-]+={0,2}$")]

    @field_validator("p256dh")
    @classmethod
    def valid_public_key(cls, value: str) -> str:
        data = decode_base64(value)
        if len(data) != 65 or data[0] != 4:
            raise ValueError("Invalid browser encryption key.")
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), data)
        return encode_base64(data)

    @field_validator("auth")
    @classmethod
    def valid_auth_key(cls, value: str) -> str:
        data = decode_base64(value)
        if len(data) != 16:
            raise ValueError("Invalid browser authentication key.")
        return encode_base64(data)


class PushSubscriptionInput(PushEndpoint):
    keys: PushKeys


class PushConfiguration(BaseModel):
    public_key: str | None


class PushStatus(BaseModel):
    subscribed: bool


def session_hash(credentials: Bearer) -> str:
    if credentials is None:
        raise invalid_credentials()
    return token_digest(credentials.credentials)


@router.get("/configuration")
def configuration(_: CurrentAccount) -> PushConfiguration:
    settings = push_settings()
    return PushConfiguration(public_key=settings.public_key if settings else None)


@router.post("/status")
def subscription_status(payload: PushEndpoint, _: CurrentAccount, credentials: Bearer, db: Db) -> PushStatus:
    settings = push_settings()
    subscribed = settings is not None and db.execute("""
        SELECT 1 FROM push_subscriptions WHERE endpoint = %s AND session_hash = %s AND vapid_public_key = %s
    """, (payload.endpoint, session_hash(credentials), settings.public_key)).fetchone() is not None
    return PushStatus(subscribed=subscribed)


@router.put("/subscription", status_code=204)
def register_subscription(payload: PushSubscriptionInput, account: CurrentAccount, credentials: Bearer, db: Db) -> None:
    settings = push_settings()
    if settings is None:
        raise HTTPException(503, "Browser push is not configured on the server.")
    digest = session_hash(credentials)
    if not db.execute("""
        SELECT 1 FROM auth_sessions WHERE token_hash = %s AND account_id = %s AND expires_at > now() FOR UPDATE
    """, (digest, account["id"])).fetchone():
        raise invalid_credentials()
    existing = db.execute("""
        SELECT p.id, p.session_hash, s.account_id, (s.expires_at > now() AND a.disabled_at IS NULL) AS active
        FROM push_subscriptions p JOIN auth_sessions s ON s.token_hash = p.session_hash
        JOIN accounts a ON a.id = s.account_id WHERE p.endpoint = %s FOR UPDATE OF p
    """, (payload.endpoint,)).fetchone()
    if existing and existing["active"] and existing["account_id"] != account["id"]:
        raise HTTPException(409, "This browser subscription belongs to another signed-in account. Enable it again to renew the browser subscription.")
    if existing and existing["session_hash"] == digest:
        db.execute("""
            UPDATE push_subscriptions SET p256dh = %s, auth_secret = %s, vapid_public_key = %s, updated_at = now()
            WHERE id = %s
        """, (payload.keys.p256dh, payload.keys.auth, settings.public_key, existing["id"]))
    else:
        db.execute("DELETE FROM push_subscriptions WHERE session_hash = %s OR id = %s",
                   (digest, existing["id"] if existing else None))
        created = db.execute("""
            INSERT INTO push_subscriptions (id, session_hash, endpoint, p256dh, auth_secret, vapid_public_key)
            VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING id
        """, (uuid4(), digest, payload.endpoint, payload.keys.p256dh, payload.keys.auth, settings.public_key)).fetchone()
        if not created:
            raise HTTPException(409, "This browser subscription changed. Try enabling notifications again.")
    db.commit()


@router.delete("/subscription", status_code=204)
def unregister_subscription(payload: PushEndpoint, _: CurrentAccount, credentials: Bearer, db: Db) -> None:
    db.execute("DELETE FROM push_subscriptions WHERE endpoint = %s AND session_hash = %s",
               (payload.endpoint, session_hash(credentials)))
    db.commit()


class PushRequestSession(requests.Session):
    def post(self, url, **kwargs):
        return super().post(url, allow_redirects=False, **kwargs)


def push_payload(row: Row) -> str:
    titles = {"hold": "Payment reminder", "confirmed": "Charging booking", "expired": "Reservation update",
              "reminder": "Charging slot reminder", "refund": "Refund update", "cancel": "Booking update",
              "complaint": "Complaint update", "listing": "Listing update", "approval": "Approval update",
              "verification": "Verification update", "appeal": "Appeal update", "station": "Station update",
              "released": "Wallet update", "withdrawal": "Withdrawal update"}
    return json.dumps({"title": f"ChargeLink · {titles.get(row['event_key'].split(':', 1)[0], 'New notification')}",
                       "body": "Open ChargeLink to view the update.", "id": str(row["notification_id"])})


def retry_delay(value: str | None, attempts: int) -> int:
    delay = 30 * (2 ** (attempts - 1))
    if value:
        try:
            requested = int(value) if value.isdigit() else int((parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds())
            delay = max(delay, requested)
        except (TypeError, ValueError, OverflowError):
            pass
    return min(delay, 1800)


def send_push(row: Row, settings: PushSettings) -> tuple[int | None, str | None]:
    if not valid_endpoint(row["endpoint"]):
        return 400, None
    headers = {"Topic": row["notification_id"].hex}
    if urlsplit(row["endpoint"]).hostname.endswith(".notify.windows.com"):
        headers.update({"X-WNS-Type": "wns/raw", "Content-Type": "application/octet-stream"})
    try:
        with PushRequestSession() as session:
            response = webpush(subscription_info={"endpoint": row["endpoint"],
                                                   "keys": {"p256dh": row["p256dh"], "auth": row["auth_secret"]}},
                               data=push_payload(row), vapid_private_key=settings.private_key, vapid_claims={"sub": settings.subject},
                               ttl=DELIVERY_TTL, timeout=5, headers=headers, requests_session=session)
            return response.status_code, None
    except WebPushException as error:
        response = error.response
        return (response.status_code, response.headers.get("Retry-After")) if response is not None else (None, None)
    except (requests.RequestException, ValueError):
        return None, None
    except Exception:
        logger.warning("Web push transport failed unexpectedly.")
        return None, None


def run_push_delivery(db: Connection) -> None:
    settings = push_settings()
    db.execute("""
        DELETE FROM push_subscriptions p USING auth_sessions s, accounts a
        WHERE p.session_hash = s.token_hash AND s.account_id = a.id
          AND (s.expires_at <= now() OR a.disabled_at IS NOT NULL)
    """)
    if settings is None:
        return
    db.execute("DELETE FROM push_subscriptions WHERE vapid_public_key <> %s", (settings.public_key,))
    db.execute("""
        UPDATE push_deliveries d SET status = 'failed' FROM notifications n
        WHERE d.notification_id = n.id AND d.status = 'pending' AND d.available_at <= now()
          AND (n.created_at < now() - interval '30 minutes' OR d.attempts >= %s)
    """, (MAX_ATTEMPTS,))
    claimed = db.execute("""
        WITH candidate AS (
            SELECT d.notification_id, d.subscription_id FROM push_deliveries d
            WHERE d.status = 'pending' AND d.available_at <= now() AND d.attempts < %s
            ORDER BY d.available_at, d.notification_id, d.subscription_id FOR UPDATE SKIP LOCKED LIMIT 1
        )
        UPDATE push_deliveries d SET attempts = attempts + 1, available_at = now() + interval '1 minute'
        FROM candidate c WHERE d.notification_id = c.notification_id AND d.subscription_id = c.subscription_id
        RETURNING d.notification_id, d.subscription_id, d.attempts
    """, (MAX_ATTEMPTS,)).fetchone()
    db.commit()
    if not claimed:
        return
    row = db.execute("""
        SELECT d.*, n.event_key, p.endpoint, p.p256dh, p.auth_secret FROM push_deliveries d
        JOIN notifications n ON n.id = d.notification_id JOIN push_subscriptions p ON p.id = d.subscription_id
        JOIN auth_sessions s ON s.token_hash = p.session_hash JOIN accounts a ON a.id = s.account_id
        WHERE d.notification_id = %s AND d.subscription_id = %s AND d.attempts = %s AND d.status = 'pending'
          AND s.expires_at > now() AND a.disabled_at IS NULL AND n.recipient_id = s.account_id
          AND p.vapid_public_key = %s
    """, (claimed["notification_id"], claimed["subscription_id"], claimed["attempts"], settings.public_key)).fetchone()
    db.commit()
    if not row:
        return
    status, retry_after = send_push(row, settings)
    if status in (404, 410):
        db.execute("DELETE FROM push_subscriptions WHERE id = %s", (row["subscription_id"],))
        return
    sent = status is not None and 200 <= status < 300
    retry = (status is None or status == 429 or status >= 500) and row["attempts"] < MAX_ATTEMPTS
    state = "sent" if sent else "pending" if retry else "failed"
    db.execute("""
        UPDATE push_deliveries SET status = %s, last_http_status = %s,
            sent_at = CASE WHEN %s THEN now() ELSE NULL END, available_at = now() + make_interval(secs => %s)
        WHERE notification_id = %s AND subscription_id = %s AND attempts = %s
    """, (state, status, sent, retry_delay(retry_after, row["attempts"]) if retry else 0,
          row["notification_id"], row["subscription_id"], row["attempts"]))
