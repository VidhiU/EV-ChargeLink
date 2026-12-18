import os
import unittest
from datetime import UTC, datetime, timedelta
from secrets import token_hex
from unittest.mock import patch
from uuid import uuid4

import jwt

from app.tokens import (ACCESS_TOKEN_LIFETIME, JWT_ALGORITHM, JWT_AUDIENCE, JWT_ISSUER,
                        decode_access_token, issue_access_token, jwt_signing_key)


class AccessTokenTests(unittest.TestCase):
    def setUp(self):
        self.account_id = uuid4()
        environment = patch.dict(os.environ, {"APP_ENV": "development", "JWT_SECRET": token_hex(32)})
        environment.start()
        jwt_signing_key.cache_clear()
        self.addCleanup(jwt_signing_key.cache_clear)
        self.addCleanup(environment.stop)

    def test_issue_and_decode(self):
        token, expiry = issue_access_token(self.account_id, "operator")
        second_token, _ = issue_access_token(self.account_id, "operator")
        self.assertEqual(decode_access_token(token), (self.account_id, "operator"))
        self.assertEqual(jwt.get_unverified_header(token)["alg"], JWT_ALGORITHM)
        self.assertNotEqual(token, second_token)
        claims = jwt.decode(token, jwt_signing_key(), algorithms=[JWT_ALGORITHM], audience=JWT_AUDIENCE, issuer=JWT_ISSUER)
        self.assertEqual(claims["exp"], int(expiry.timestamp()))
        self.assertEqual(claims["exp"] - claims["iat"], int(ACCESS_TOKEN_LIFETIME.total_seconds()))
        self.assertEqual(claims["token_use"], "access")
        self.assertNotIn("email", claims)
        self.assertNotIn("phone", claims)

    def test_invalid_claims(self):
        token, _ = issue_access_token(self.account_id, "driver")
        claims = jwt.decode(token, jwt_signing_key(), algorithms=[JWT_ALGORITHM], audience=JWT_AUDIENCE, issuer=JWT_ISSUER)
        now = datetime.now(UTC)
        invalid_claims = [
            {"exp": now - timedelta(seconds=1)},
            {"nbf": now + timedelta(minutes=1)},
            {"iss": "other-issuer"},
            {"aud": "other-service"},
            {"role": "unknown"},
            {"token_use": "refresh"},
            {"sub": "invalid-uuid"},
            {"jti": "invalid-uuid"},
        ]
        for change in invalid_claims:
            with self.subTest(change=change):
                invalid = jwt.encode({**claims, **change}, jwt_signing_key(), algorithm=JWT_ALGORITHM)
                with self.assertRaises(jwt.InvalidTokenError):
                    decode_access_token(invalid)
        del claims["jti"]
        with self.assertRaises(jwt.InvalidTokenError):
            decode_access_token(jwt.encode(claims, jwt_signing_key(), algorithm=JWT_ALGORITHM))

    def test_signature_and_algorithm(self):
        token, _ = issue_access_token(self.account_id, "admin")
        claims = jwt.decode(token, jwt_signing_key(), algorithms=[JWT_ALGORITHM], audience=JWT_AUDIENCE, issuer=JWT_ISSUER)
        tokens = [
            jwt.encode(claims, token_hex(32), algorithm=JWT_ALGORITHM),
            jwt.encode(claims, None, algorithm="none"),
            jwt.encode(claims, token_hex(64), algorithm="HS384"),
            jwt.encode(claims, jwt_signing_key(), algorithm=JWT_ALGORITHM, headers={"typ": "other"}),
            "old-opaque-session-token",
        ]
        for invalid in tokens:
            with self.assertRaises(jwt.InvalidTokenError):
                decode_access_token(invalid)

    def test_signing_key_configuration(self):
        with patch.dict(os.environ, {"APP_ENV": "production", "JWT_SECRET": ""}):
            jwt_signing_key.cache_clear()
            with self.assertRaises(RuntimeError):
                jwt_signing_key()
        with patch.dict(os.environ, {"APP_ENV": "development", "JWT_SECRET": "short"}):
            jwt_signing_key.cache_clear()
            with self.assertRaises(RuntimeError):
                jwt_signing_key()
        with patch.dict(os.environ, {"APP_ENV": "development", "JWT_SECRET": ""}):
            jwt_signing_key.cache_clear()
            key = jwt_signing_key()
            self.assertEqual(len(key), 32)
            self.assertEqual(jwt_signing_key(), key)


if __name__ == "__main__":
    unittest.main()
