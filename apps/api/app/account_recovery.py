from datetime import UTC, datetime
from os import getenv

from email_validator import EmailNotValidError
from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, SecretStr

from app.auth import Bearer, CurrentAccount, lock_current_session, normalize_account_email, password_hash, shared_demo_account
from app.database import Connection, Db, Row
from app.email_links import EmailPurpose, MailSettings, mail_settings, queue_email_link, revoke_email_links, signed_link_id
from app.events import audit, notify
from app.schemas import Email, Role, validate_new_password


router = APIRouter(prefix="/auth", tags=["account recovery"])
RESET_REQUEST_MESSAGE = "If this address matches an eligible account, a password reset email will be sent."


class EmailConfiguration(BaseModel):
    enabled: bool


class ResetRequest(BaseModel):
    role: Role
    email: Email


class EmailLinkRequestResult(BaseModel):
    message: str


class ConfirmLink(BaseModel):
    token: SecretStr


class ResetPassword(ConfirmLink):
    new_password: SecretStr


def required_mail_settings() -> MailSettings:
    settings = mail_settings()
    if settings is None:
        raise HTTPException(503, "Account email delivery is currently unavailable.")
    return settings


def eligible_account(account: Row | None) -> bool:
    return bool(account and account["disabled_at"] is None and account["email"] and account["password_hash"]
                and not shared_demo_account(account) and (not account["demo_only"] or getenv("APP_ENV") == "development"))


def invalid_link() -> HTTPException:
    return HTTPException(422, "This email link is invalid or has expired. Request a new link.")


def lock_email_link(db: Connection, token: str, purpose: EmailPurpose, settings: MailSettings) -> tuple[Row, Row]:
    link_id = signed_link_id(settings, token, purpose)
    if link_id is None:
        raise invalid_link()
    owner = db.execute("SELECT account_id FROM account_email_links WHERE id = %s AND purpose = %s",
                       (link_id, purpose)).fetchone()
    if owner is None:
        raise invalid_link()
    # Match the account-first lock order for password changes and new link requests.
    account = db.execute("SELECT * FROM accounts WHERE id = %s FOR UPDATE", (owner["account_id"],)).fetchone()
    if not eligible_account(account):
        raise invalid_link()
    link = db.execute("""
        SELECT * FROM account_email_links WHERE id = %s AND account_id = %s AND email = %s AND purpose = %s
          AND expires_at > clock_timestamp() AND consumed_at IS NULL AND revoked_at IS NULL FOR UPDATE
    """, (link_id, account["id"], account["email"], purpose)).fetchone()
    if link is None or link["expires_at"] <= datetime.now(UTC):
        raise invalid_link()
    return account, link


@router.get("/email/configuration")
def email_configuration(response: Response) -> EmailConfiguration:
    response.headers["Cache-Control"] = "no-store"
    return EmailConfiguration(enabled=mail_settings() is not None)


@router.post("/password/reset/request", status_code=202)
def request_password_reset(payload: ResetRequest, db: Db, response: Response) -> EmailLinkRequestResult:
    required_mail_settings()
    response.headers["Cache-Control"] = "no-store"
    try:
        email = normalize_account_email(payload.email)
    except EmailNotValidError:
        return EmailLinkRequestResult(message=RESET_REQUEST_MESSAGE)
    account = db.execute("SELECT * FROM accounts WHERE email = %s AND role = %s FOR UPDATE",
                         (email, payload.role)).fetchone()
    if eligible_account(account):
        queue_email_link(db, account["id"], account["email"], "reset_password")
    db.commit()
    return EmailLinkRequestResult(message=RESET_REQUEST_MESSAGE)


@router.post("/email/verification/request", status_code=202)
def request_email_verification(account: CurrentAccount, credentials: Bearer, db: Db, response: Response) -> EmailLinkRequestResult:
    required_mail_settings()
    locked, _ = lock_current_session(db, account, credentials)
    if not eligible_account(locked):
        raise HTTPException(409, "Email verification is unavailable for this account.")
    response.headers["Cache-Control"] = "no-store"
    if locked["email_verified_at"] is not None:
        return EmailLinkRequestResult(message="Your email is already verified.")
    queued = queue_email_link(db, locked["id"], locked["email"], "verify_email")
    db.commit()
    return EmailLinkRequestResult(message="Verification email queued. Check your inbox." if queued else
                                  "A verification email was recently requested. Check your inbox or try again later.")


@router.post("/email/verification/confirm", status_code=204)
def confirm_email(payload: ConfirmLink, db: Db) -> None:
    account, link = lock_email_link(db, payload.token.get_secret_value(), "verify_email", required_mail_settings())
    db.execute("UPDATE account_email_links SET consumed_at = now() WHERE id = %s", (link["id"],))
    db.execute("UPDATE accounts SET email_verified_at = coalesce(email_verified_at, now()) WHERE id = %s", (account["id"],))
    revoke_email_links(db, account["id"], "verify_email")
    audit(db, "account_email_verified", account["id"], account["id"])
    db.commit()


@router.post("/password/reset", status_code=204)
def reset_password(payload: ResetPassword, db: Db) -> None:
    settings = required_mail_settings()
    password = payload.new_password.get_secret_value()
    try:
        validate_new_password(password)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    account, link = lock_email_link(db, payload.token.get_secret_value(), "reset_password", settings)
    db.execute("UPDATE account_email_links SET consumed_at = now() WHERE id = %s", (link["id"],))
    db.execute("""
        UPDATE accounts SET password_hash = %s, password_changed_at = now(),
            email_verified_at = coalesce(email_verified_at, now()) WHERE id = %s
    """, (password_hash.hash(password), account["id"]))
    db.execute("DELETE FROM auth_sessions WHERE account_id = %s", (account["id"],))
    revoke_email_links(db, account["id"])
    audit(db, "account_password_reset", account["id"], account["id"])
    notify(db, account["id"], f"security:reset:{link['id']}", "Your password was reset and previous sessions were signed out.",
           f"/{account['role']}/profile")
    db.commit()
