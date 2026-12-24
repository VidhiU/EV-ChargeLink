import hmac
import logging
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from os import getenv
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from email_validator import EmailNotValidError, validate_email

from app.database import Connection, Row


logger = logging.getLogger(__name__)
EmailPurpose = Literal["verify_email", "reset_password"]
LINK_LIFETIME_MINUTES = {"verify_email": 1440, "reset_password": 30}
MAX_DELIVERY_ATTEMPTS = 4


@dataclass(frozen=True)
class MailSettings:
    host: str
    port: int
    sender: str
    security: str
    username: str
    password: str
    public_origin: str
    signing_key: bytes


def mail_settings() -> MailSettings | None:
    host = getenv("SMTP_HOST", "").strip()
    sender = getenv("SMTP_FROM", "").strip()
    origin = getenv("APP_PUBLIC_ORIGIN", "").rstrip("/")
    key = getenv("ACCOUNT_EMAIL_SECRET", "").encode()
    security = getenv("SMTP_SECURITY", "starttls").lower()
    development = getenv("APP_ENV") == "development"
    if not host or not sender or len(key) < 32 or security not in ("starttls", "tls", "none"):
        return None
    if security == "none" and not development:
        return None
    try:
        port = int(getenv("SMTP_PORT", "465" if security == "tls" else "587"))
        parsed = urlsplit(origin)
        # Never derive an account action link from an incoming Host header.
        valid_origin = (parsed.scheme == "https" or (development and parsed.scheme == "http"
                        and parsed.hostname in ("localhost", "127.0.0.1", "::1")))
        if not (valid_origin and parsed.hostname and parsed.port != 0 and not parsed.username and not parsed.password
                and not parsed.path and not parsed.query and not parsed.fragment and 1 <= port <= 65535):
            return None
        if any(character.isspace() for character in host + origin) or "\r" in sender or "\n" in sender:
            return None
        sender = validate_email(sender, check_deliverability=False, test_environment=development,
                                allow_smtputf8=False).ascii_email
    except (ValueError, EmailNotValidError):
        return None
    username, password = getenv("SMTP_USERNAME", ""), getenv("SMTP_PASSWORD", "")
    if bool(username) != bool(password):
        return None
    return MailSettings(host, port, sender, security, username, password, origin, key)


def queue_email_link(db: Connection, account_id: UUID, email: str, purpose: EmailPurpose) -> bool:
    """The caller holds the account lock, or has just inserted the account."""
    recent = db.execute("""
        SELECT count(*) AS count, max(created_at) > now() - interval '1 minute' AS cooling_down
        FROM account_email_links WHERE account_id = %s AND purpose = %s AND created_at > now() - interval '1 hour'
    """, (account_id, purpose)).fetchone()
    if recent["count"] >= 5 or recent["cooling_down"]:
        return False
    db.execute("""
        INSERT INTO account_email_links (id, account_id, email, purpose, expires_at)
        VALUES (%s, %s, %s, %s, now() + %s * interval '1 minute')
    """, (uuid4(), account_id, email, purpose, LINK_LIFETIME_MINUTES[purpose]))
    return True


def revoke_email_links(db: Connection, account_id: UUID, purpose: EmailPurpose | None = None) -> None:
    db.execute("""
        UPDATE account_email_links SET revoked_at = now()
        WHERE account_id = %s AND consumed_at IS NULL AND revoked_at IS NULL
          AND (%s::text IS NULL OR purpose = %s)
    """, (account_id, purpose, purpose))


def link_signature(settings: MailSettings, link_id: UUID, purpose: EmailPurpose) -> str:
    return hmac.digest(settings.signing_key, f"chargelink-email-link:v1:{purpose}:{link_id}".encode(), "sha256").hex()


def signed_link_id(settings: MailSettings, token: str, purpose: EmailPurpose) -> UUID | None:
    if len(token) != 101 or token[36] != ".":
        return None
    try:
        link_id = UUID(token[:36])
    except ValueError:
        return None
    signature = token[37:]
    if not signature.isascii() or not hmac.compare_digest(signature, link_signature(settings, link_id, purpose)):
        return None
    return link_id


def email_message(settings: MailSettings, link: Row) -> EmailMessage:
    purpose = link["purpose"]
    token = f"{link['id']}.{link_signature(settings, link['id'], purpose)}"
    password_reset = purpose == "reset_password"
    path = "reset-password" if password_reset else "verify-email"
    title = "Reset your ChargeLink password" if password_reset else "Verify your ChargeLink email"
    lifetime = "30 minutes" if password_reset else "24 hours"
    message = EmailMessage()
    message["From"] = settings.sender
    message["To"] = link["email"]
    message["Subject"] = title
    # Fragments are kept out of HTTP access logs. The web page submits the token only on confirmation.
    message.set_content(f"{title}\n\nOpen this single-use link within {lifetime}:\n"
                        f"{settings.public_origin}/account/{path}#token={token}\n\n"
                        "If you did not request this, you can ignore this email.")
    return message


def send_link_email(settings: MailSettings, link: Row) -> None:
    context = ssl.create_default_context()
    if settings.security == "tls":
        connection = smtplib.SMTP_SSL(settings.host, settings.port, timeout=10, context=context)
    else:
        connection = smtplib.SMTP(settings.host, settings.port, timeout=10)
    with connection as smtp:
        if settings.security == "starttls":
            smtp.starttls(context=context)
        if settings.username:
            smtp.login(settings.username, settings.password)
        smtp.send_message(email_message(settings, link))


def run_email_delivery(db: Connection) -> None:
    settings = mail_settings()
    if settings is None:
        return
    link = db.execute("""
        SELECT l.* FROM account_email_links l JOIN accounts a ON a.id = l.account_id
        WHERE l.sent_at IS NULL AND l.consumed_at IS NULL AND l.revoked_at IS NULL AND l.attempts < %s
          AND l.next_attempt_at <= now() AND l.expires_at > now()
          AND a.disabled_at IS NULL AND a.email = l.email AND a.password_hash IS NOT NULL
          AND (l.purpose <> 'verify_email' OR a.email_verified_at IS NULL)
          AND (NOT a.demo_only OR %s)
          AND NOT (a.demo_only AND a.email = concat(a.role, '@chargelink.test'))
        ORDER BY l.next_attempt_at, l.created_at LIMIT 1 FOR UPDATE OF l SKIP LOCKED
    """, (MAX_DELIVERY_ATTEMPTS, getenv("APP_ENV") == "development")).fetchone()
    if link is None:
        return
    try:
        send_link_email(settings, link)
    except (OSError, smtplib.SMTPException, ValueError):
        attempts = link["attempts"] + 1
        db.execute("""
            UPDATE account_email_links SET attempts = %s, next_attempt_at = now() + %s * interval '1 second'
            WHERE id = %s
        """, (attempts, 30 * 2 ** (attempts - 1), link["id"]))
        logger.warning("Account email delivery failed (attempt %s of %s).", attempts, MAX_DELIVERY_ATTEMPTS)
    else:
        db.execute("UPDATE account_email_links SET sent_at = now(), attempts = attempts + 1 WHERE id = %s", (link["id"],))
