from datetime import UTC, datetime, timedelta
from functools import lru_cache
from os import getenv
from secrets import token_bytes
from uuid import UUID, uuid4

import jwt
from jwt import InvalidTokenError

from app.schemas import Role

JWT_ALGORITHM = "HS256"
JWT_ISSUER = "chargelink-api"
JWT_AUDIENCE = "chargelink"
ACCESS_TOKEN_LIFETIME = timedelta(hours=8)


@lru_cache(maxsize=1)
def jwt_signing_key() -> bytes:
    secret = getenv("JWT_SECRET", "")
    if not secret:
        if getenv("APP_ENV") == "development":
            return token_bytes(32)
        raise RuntimeError("JWT_SECRET is required outside development.")
    key = secret.encode("utf-8")
    if len(key) < 32:
        raise RuntimeError("JWT_SECRET must contain at least 32 bytes of key material.")
    return key


def issue_access_token(account_id: UUID, role: Role) -> tuple[str, datetime]:
    issued_at = datetime.now(UTC).replace(microsecond=0)
    expires_at = issued_at + ACCESS_TOKEN_LIFETIME
    token = jwt.encode({
        "sub": str(account_id),
        "role": role,
        "jti": str(uuid4()),
        "iss": JWT_ISSUER,
        "aud": JWT_AUDIENCE,
        "iat": issued_at,
        "nbf": issued_at,
        "exp": expires_at,
        "token_use": "access",
    }, jwt_signing_key(), algorithm=JWT_ALGORITHM, headers={"typ": "JWT"})
    return token, expires_at


def decode_access_token(token: str) -> tuple[UUID, Role]:
    key = jwt_signing_key()
    try:
        decoded = jwt.decode_complete(
            token, key, algorithms=[JWT_ALGORITHM], issuer=JWT_ISSUER, audience=JWT_AUDIENCE,
            options={"require": ["sub", "role", "jti", "iss", "aud", "iat", "nbf", "exp", "token_use"],
                     "strict_aud": True},
        )
    except (TypeError, ValueError, OverflowError) as exc:
        raise InvalidTokenError("Invalid access token claims.") from exc
    claims = decoded["payload"]
    role = claims["role"]
    if decoded["header"].get("typ") != "JWT" or claims["token_use"] != "access" or role not in ("driver", "operator", "admin"):
        raise InvalidTokenError("Invalid access token claims.")
    try:
        account_id = UUID(claims["sub"])
        UUID(claims["jti"])
    except (ValueError, TypeError, AttributeError) as exc:
        raise InvalidTokenError("Invalid token identifier.") from exc
    return account_id, role
