from datetime import UTC, datetime
from hashlib import sha256
from os import getenv
from secrets import compare_digest, token_urlsafe
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import InvalidTokenError
from pwdlib import PasswordHash
from pydantic import BaseModel, StringConstraints
from psycopg.errors import UniqueViolation

from app.database import Connection, Db, Row
from app.schemas import DemoOperatorPhone, Identity, OtpStart, OtpStarted, OtpVerify, PasswordLogin, PayoutDestination, Role, SessionStarted
from app.tokens import decode_access_token, issue_access_token

DEMO_DRIVER_PHONE = "+919000000001"
DEMO_DRIVER_CODE = "424242"
router = APIRouter(prefix="/auth", tags=["authentication"])
bearer = HTTPBearer(auto_error=False, bearerFormat="JWT", description="Access token issued by ChargeLink sign-in.")
Bearer = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]
password_hash = PasswordHash.recommended()
dummy_password_hash = password_hash.hash(token_urlsafe())


class DemoOperatorSignup(BaseModel):
    display_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    company: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    operator_type: Literal["authorized", "private"]
    email: Annotated[str, StringConstraints(strip_whitespace=True, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.test$")]
    password: Annotated[str, StringConstraints(min_length=12, max_length=256)]
    phone: DemoOperatorPhone | None = None
    payout_destination: PayoutDestination = "demo_wallet"


def is_demo_phone(phone: str) -> bool:
    return phone.startswith("+919000000") and len(phone) == len(DEMO_DRIVER_PHONE)


def require_development() -> None:
    if getenv("APP_ENV") != "development":
        raise HTTPException(404, "This demo feature runs in development.")


def invalid_credentials() -> HTTPException:
    return HTTPException(401, "Sign-in details did not match.", headers={"WWW-Authenticate": "Bearer"})


def token_digest(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def create_session(db: Connection, account: Row) -> SessionStarted:
    token, expires_at = issue_access_token(account["id"], account["role"])
    db.execute("INSERT INTO auth_sessions (token_hash, account_id, expires_at) VALUES (%s, %s, %s)",
               (token_digest(token), account["id"], expires_at))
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
        SELECT a.id, a.role, a.display_name, a.demo_only
        FROM accounts a JOIN auth_sessions s ON s.account_id = a.id
        WHERE s.token_hash = %s AND s.expires_at > now() AND a.disabled_at IS NULL
          AND a.id = %s AND a.role = %s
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


@router.post("/driver/otp")
def start_otp(payload: OtpStart, db: Db) -> OtpStarted:
    require_development()
    if not is_demo_phone(payload.phone):
        raise HTTPException(400, "Use a synthetic phone number such as +919000000001.")
    db.execute("""
        INSERT INTO accounts (id, role, display_name, phone, demo_only) VALUES (%s, 'driver', 'Driver', %s, true)
        ON CONFLICT (phone) DO NOTHING
    """, (uuid4(), payload.phone))
    account = db.execute("""
        SELECT id FROM accounts WHERE phone = %s AND role = 'driver' AND demo_only AND disabled_at IS NULL FOR UPDATE
    """, (payload.phone,)).fetchone()
    if account is None:
        raise HTTPException(404, "The demo driver account has not been seeded.")
    challenge = db.execute("""
        SELECT id, expires_at FROM otp_challenges
        WHERE account_id = %s AND consumed_at IS NULL AND expires_at > now()
        ORDER BY created_at DESC LIMIT 1
    """, (account["id"],)).fetchone()
    if challenge is None:
        challenge = db.execute("""
            INSERT INTO otp_challenges (id, account_id, expires_at)
            VALUES (%s, %s, now() + interval '5 minutes') RETURNING id, expires_at
        """, (uuid4(), account["id"])).fetchone()
    db.commit()
    return OtpStarted(challenge_id=challenge["id"], expires_at=challenge["expires_at"])


@router.post("/driver/verify")
def verify_otp(payload: OtpVerify, db: Db, response: Response) -> SessionStarted:
    require_development()
    challenge = db.execute("SELECT * FROM otp_challenges WHERE id = %s FOR UPDATE", (payload.challenge_id,)).fetchone()
    if challenge is None or challenge["consumed_at"] or challenge["expires_at"] <= datetime.now(UTC):
        raise HTTPException(401, "This code has expired. Request a new one.")
    if challenge["failed_attempts"] >= 5:
        raise HTTPException(429, "Too many attempts. Wait for the code to expire.")
    if not compare_digest(payload.code, DEMO_DRIVER_CODE):
        db.execute("UPDATE otp_challenges SET failed_attempts = failed_attempts + 1 WHERE id = %s", (payload.challenge_id,))
        db.commit()
        raise HTTPException(401, "The code did not match.")
    account = db.execute("""
        SELECT id, role, display_name, phone FROM accounts
        WHERE id = %s AND role = 'driver' AND demo_only AND disabled_at IS NULL
    """, (challenge["account_id"],)).fetchone()
    if account is None or not is_demo_phone(account["phone"]):
        raise invalid_credentials()
    db.execute("UPDATE otp_challenges SET consumed_at = now() WHERE id = %s", (payload.challenge_id,))
    response.headers["Cache-Control"] = "no-store"
    return create_session(db, account)


@router.post("/password")
def login(payload: PasswordLogin, db: Db, response: Response) -> SessionStarted:
    account = db.execute("""
        SELECT id, role, display_name, demo_only, password_hash FROM accounts
        WHERE email = %s AND role = %s AND disabled_at IS NULL
    """, (payload.email.lower(), payload.role)).fetchone()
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
    return create_session(db, account)


@router.post("/operator/signup", status_code=201)
def demo_operator_signup(payload: DemoOperatorSignup, db: Db, response: Response) -> SessionStarted:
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
    response.headers["Cache-Control"] = "no-store"
    return create_session(db, account)


@router.delete("/session", status_code=204)
def logout(db: Db, credentials: Bearer) -> None:
    if credentials is not None:
        db.execute("DELETE FROM auth_sessions WHERE token_hash = %s", (token_digest(credentials.credentials),))
        db.commit()
