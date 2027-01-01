from datetime import datetime
from hashlib import sha256
from os import getenv
from secrets import token_urlsafe
from typing import Annotated, Literal
from uuid import UUID, uuid4

from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import InvalidTokenError
from pwdlib import PasswordHash
from pydantic import BaseModel, SecretStr, StringConstraints, field_validator
from psycopg.errors import UniqueViolation

from app.database import Connection, Db, Row
from app.email_links import mail_settings, queue_email_link, revoke_email_links
from app.events import audit
from app.schemas import (DemoOperatorPhone, Email, Identity, NewPassword, PasswordLogin,
                         PayoutDestination, Role, SessionStarted, validate_new_password)
from app.tokens import decode_access_token, issue_access_token

router = APIRouter(prefix="/auth", tags=["authentication"])
bearer = HTTPBearer(auto_error=False, bearerFormat="JWT", description="Access token issued by ChargeLink sign-in.")
Bearer = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]
password_hash = PasswordHash.recommended()
dummy_password_hash = password_hash.hash(token_urlsafe())


def normalize_account_email(email: str) -> str:
    result = validate_email(email, check_deliverability=False, test_environment=getenv("APP_ENV") == "development",
                            allow_smtputf8=False)
    return result.ascii_email.lower()


class DriverSignup(BaseModel):
    display_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    email: Email
    password: NewPassword

    @field_validator("email")
    @classmethod
    def validate_address(cls, email: str) -> str:
        try:
            return normalize_account_email(email)
        except EmailNotValidError as exc:
            raise ValueError("Enter a valid email address.") from exc


class DemoOperatorSignup(BaseModel):
    display_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    company: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    operator_type: Literal["authorized", "private"]
    email: Annotated[str, StringConstraints(strip_whitespace=True, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.test$")]
    password: NewPassword
    phone: DemoOperatorPhone | None = None
    payout_destination: PayoutDestination = "demo_wallet"

    @field_validator("email")
    @classmethod
    def validate_address(cls, email: str) -> str:
        try:
            return normalize_account_email(email)
        except EmailNotValidError as exc:
            raise ValueError("Enter a valid email address ending in .test.") from exc


class PasswordChange(BaseModel):
    current_password: SecretStr
    new_password: SecretStr


class ActiveSession(BaseModel):
    id: UUID
    current: bool
    client_label: str | None
    created_at: datetime
    expires_at: datetime


class AccountSecurity(BaseModel):
    display_name: str
    email: str
    phone: str | None
    created_at: datetime
    last_signed_in_at: datetime | None
    password_changed_at: datetime | None
    can_change_password: bool
    email_verified_at: datetime | None
    email_verification_available: bool
    sessions: list[ActiveSession]
    approval_revocations: int | None = None
    escalated_resolutions: int | None = None


def require_development() -> None:
    if getenv("APP_ENV") != "development":
        raise HTTPException(404, "This demo feature runs in development.")


def invalid_credentials() -> HTTPException:
    return HTTPException(401, "Sign-in details did not match.", headers={"WWW-Authenticate": "Bearer"})


def token_digest(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def browser_label(request: Request) -> str | None:
    agent = request.headers.get("user-agent", "").lower()
    if not agent:
        return None
    platforms = (("android", "Android"), ("iphone", "iOS"), ("ipad", "iPadOS"), ("windows", "Windows"),
                 ("macintosh", "macOS"), ("linux", "Linux"))
    browsers = (("edg/", "Edge"), ("opr/", "Opera"), ("firefox/", "Firefox"), ("fxios/", "Firefox"),
                ("chrome/", "Chrome"), ("crios/", "Chrome"), ("safari/", "Safari"))
    platform = next((label for marker, label in platforms if marker in agent), None)
    browser = next((label for marker, label in browsers if marker in agent), "Other client")
    return f"{browser} on {platform}" if platform else browser


def shared_demo_account(account: Row) -> bool:
    return account["demo_only"] and account["email"] == f"{account['role']}@chargelink.test"


def create_session(db: Connection, account: Row, *, client_label: str | None = None) -> SessionStarted:
    token, expires_at = issue_access_token(account["id"], account["role"])
    db.execute("INSERT INTO auth_sessions (token_hash, account_id, expires_at, client_label) VALUES (%s, %s, %s, %s)",
               (token_digest(token), account["id"], expires_at, client_label))
    db.execute("UPDATE accounts SET last_signed_in_at = now() WHERE id = %s", (account["id"],))
    db.commit()
    return SessionStarted(token=token, expires_at=expires_at, account=Identity.model_validate(account))


def current_account(db: Db, credentials: Bearer) -> Row:
    if credentials is None:
        raise invalid_credentials()
    try:
        account_id, role = decode_access_token(credentials.credentials)
    except InvalidTokenError as exc:
        raise invalid_credentials() from exc
    account = db.execute("""
        SELECT a.id, a.role, a.display_name, a.demo_only, a.email
        FROM accounts a JOIN auth_sessions s ON s.account_id = a.id
        WHERE s.token_hash = %s AND s.expires_at > now() AND a.disabled_at IS NULL
          AND a.id = %s AND a.role = %s AND a.email IS NOT NULL AND a.password_hash IS NOT NULL
    """, (token_digest(credentials.credentials), account_id, role)).fetchone()
    if account is None or (account["demo_only"] and getenv("APP_ENV") != "development"):
        raise invalid_credentials()
    return account


CurrentAccount = Annotated[Row, Depends(current_account)]


def require_role(role: Role):
    def authorized(account: CurrentAccount) -> Row:
        if account["role"] != role:
            raise HTTPException(403, "This workspace requires a different role.")
        return account

    return authorized


Driver = Annotated[Row, Depends(require_role("driver"))]
Operator = Annotated[Row, Depends(require_role("operator"))]
Admin = Annotated[Row, Depends(require_role("admin"))]


@router.post("/driver/signup", status_code=201)
def driver_signup(payload: DriverSignup, db: Db, response: Response, request: Request) -> SessionStarted:
    account = db.execute("""
        INSERT INTO accounts (id, role, display_name, email, password_hash, demo_only)
        VALUES (%s, 'driver', %s, %s, %s, false)
        ON CONFLICT (email) DO NOTHING RETURNING id, role, display_name
    """, (uuid4(), payload.display_name, payload.email, password_hash.hash(payload.password))).fetchone()
    if account is None:
        raise HTTPException(409, "That email is already registered. Sign in with your existing account.")
    if mail_settings() is not None:
        queue_email_link(db, account["id"], payload.email, "verify_email")
    response.headers["Cache-Control"] = "no-store"
    return create_session(db, account, client_label=browser_label(request))


@router.post("/password")
def login(payload: PasswordLogin, db: Db, response: Response, request: Request) -> SessionStarted:
    email = payload.email.lower()
    if payload.role in ("driver", "admin"):
        try:
            email = normalize_account_email(payload.email)
        except EmailNotValidError as exc:
            raise invalid_credentials() from exc
    account = db.execute("""
        SELECT id, role, display_name, demo_only, password_hash FROM accounts
        WHERE email = %s AND role = %s AND disabled_at IS NULL FOR UPDATE
    """, (email, payload.role)).fetchone()
    if account is not None and account["demo_only"] and getenv("APP_ENV") != "development":
        account = None
    stored = account["password_hash"] if account else None
    valid, updated = password_hash.verify_and_update(payload.password, stored or dummy_password_hash)
    if account is None or not stored or not valid:
        raise invalid_credentials()
    if updated is not None:
        db.execute("UPDATE accounts SET password_hash = %s WHERE id = %s AND password_hash = %s",
                   (updated, account["id"], stored))
    response.headers["Cache-Control"] = "no-store"
    return create_session(db, account, client_label=browser_label(request))


@router.post("/operator/signup", status_code=201)
def demo_operator_signup(payload: DemoOperatorSignup, db: Db, response: Response, request: Request) -> SessionStarted:
    require_development()
    try:
        account = db.execute("""
            INSERT INTO accounts (id, role, display_name, email, phone, password_hash, demo_only)
            VALUES (%s,'operator',%s,%s,%s,%s,true) ON CONFLICT (email) DO NOTHING RETURNING id, role, display_name
        """, (uuid4(), payload.display_name, payload.email.lower(), payload.phone, password_hash.hash(payload.password))).fetchone()
    except UniqueViolation as exc:
        raise HTTPException(409, "That demo phone is already associated with an account.") from exc
    if account is None:
        raise HTTPException(409, "That demo email is already registered.")
    db.execute("INSERT INTO operator_profiles (account_id, name, operator_type, payout_destination) VALUES (%s,%s,%s,%s)",
               (account["id"], payload.company, payload.operator_type, payload.payout_destination))
    if mail_settings() is not None:
        queue_email_link(db, account["id"], payload.email.lower(), "verify_email")
    response.headers["Cache-Control"] = "no-store"
    return create_session(db, account, client_label=browser_label(request))


@router.get("/security")
def account_security(account: CurrentAccount, credentials: Bearer, db: Db, response: Response) -> AccountSecurity:
    if credentials is None:
        raise invalid_credentials()
    digest = token_digest(credentials.credentials)
    details = db.execute("""
        SELECT id, role, demo_only, display_name, email, phone, created_at, last_signed_in_at, password_changed_at, email_verified_at
        FROM accounts WHERE id = %s
    """, (account["id"],)).fetchone()
    sessions = db.execute("""
        SELECT public_id AS id, token_hash = %s AS "current", client_label, created_at, expires_at
        FROM auth_sessions WHERE account_id = %s AND expires_at > now()
        ORDER BY "current" DESC, created_at DESC, public_id DESC
    """, (digest, account["id"])).fetchall()
    if account["role"] == "admin":
        activity = db.execute("""
            SELECT count(*) FILTER (WHERE action = 'listing_approval_revoked') AS approval_revocations,
                   count(*) FILTER (WHERE action = 'complaint_resolve') AS escalated_resolutions
            FROM audit_log WHERE actor_id = %s
        """, (account["id"],)).fetchone()
        details.update(activity)
    response.headers["Cache-Control"] = "no-store"
    can_change_password = not shared_demo_account(details)
    return AccountSecurity(**details, can_change_password=can_change_password,
                           email_verification_available=can_change_password and mail_settings() is not None, sessions=sessions)


def lock_current_session(db: Connection, account: Row, credentials: Bearer) -> tuple[Row, Row]:
    if credentials is None:
        raise invalid_credentials()
    locked = db.execute("SELECT * FROM accounts WHERE id = %s AND disabled_at IS NULL FOR UPDATE", (account["id"],)).fetchone()
    session = db.execute("""
        SELECT public_id, client_label FROM auth_sessions WHERE account_id = %s AND token_hash = %s AND expires_at > now()
        FOR UPDATE
    """, (account["id"], token_digest(credentials.credentials))).fetchone()
    if locked is None or session is None:
        raise invalid_credentials()
    return locked, session


@router.post("/password/change")
def change_password(payload: PasswordChange, account: CurrentAccount, credentials: Bearer, db: Db,
                    response: Response) -> SessionStarted:
    current = payload.current_password.get_secret_value()
    new = payload.new_password.get_secret_value()
    try:
        validate_new_password(new)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if not 1 <= len(current) <= 256 or new == current:
        raise HTTPException(422, "Use a different password of 12 to 256 characters and enter your current password.")
    locked, session = lock_current_session(db, account, credentials)
    if shared_demo_account(locked):
        raise HTTPException(409, "The shared demo account uses its published password.")
    if not password_hash.verify(current, locked["password_hash"]):
        raise HTTPException(422, "The current password is incorrect.")
    db.execute("UPDATE accounts SET password_hash = %s, password_changed_at = now() WHERE id = %s",
               (password_hash.hash(new), account["id"]))
    db.execute("DELETE FROM auth_sessions WHERE account_id = %s", (account["id"],))
    revoke_email_links(db, account["id"], "reset_password")
    audit(db, "account_password_changed", account["id"], account["id"])
    response.headers["Cache-Control"] = "no-store"
    return create_session(db, locked, client_label=session["client_label"])


@router.delete("/sessions/{session_id}", status_code=204)
def revoke_session(session_id: UUID, account: CurrentAccount, credentials: Bearer, db: Db) -> None:
    _, current = lock_current_session(db, account, credentials)
    if current["public_id"] == session_id:
        raise HTTPException(409, "Use Sign out to end your current session.")
    removed = db.execute("""
        DELETE FROM auth_sessions WHERE public_id = %s AND account_id = %s AND expires_at > now() RETURNING public_id
    """, (session_id, account["id"])).fetchone()
    if removed is None:
        raise HTTPException(404, "Active session not found.")
    audit(db, "account_session_revoked", session_id, account["id"])
    db.commit()


@router.delete("/sessions", status_code=204)
def revoke_all_sessions(account: CurrentAccount, credentials: Bearer, db: Db) -> None:
    lock_current_session(db, account, credentials)
    removed = db.execute("DELETE FROM auth_sessions WHERE account_id = %s", (account["id"],))
    audit(db, "account_sessions_revoked", account["id"], account["id"], data={"session_count": removed.rowcount})
    db.commit()


@router.delete("/session", status_code=204)
def logout(db: Db, credentials: Bearer) -> None:
    if credentials is not None:
        removed = db.execute("DELETE FROM auth_sessions WHERE token_hash = %s RETURNING public_id, account_id",
                             (token_digest(credentials.credentials),)).fetchone()
        if removed:
            audit(db, "account_signed_out", removed["public_id"], removed["account_id"])
        db.commit()
