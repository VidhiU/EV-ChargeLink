import json
import os
import secrets
import socket
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen
from uuid import uuid4
from unittest.mock import patch

import psycopg
from psycopg import sql

from app.database import connect
from app.email_links import email_message, mail_settings, run_email_delivery
from app.migrate import migrate
from app.provision_admin import provision_admin
from app.seed import seed


class AccountRecoveryTests(unittest.TestCase):
    def call(self, path, *, token=None, payload=None, method=None, expected=200):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        if payload is not None:
            headers["Content-Type"] = "application/json"
        request = Request(self.url + path, headers=headers, method=method,
                          data=json.dumps(payload).encode() if payload is not None else None)
        try:
            response = urlopen(request, timeout=10)
        except HTTPError as error:
            response = error
        with response:
            allowed = expected if isinstance(expected, tuple) else (expected,)
            self.assertIn(response.status, allowed, f"Unexpected status for {path}")
            body = response.read()
            return response.status, json.loads(body) if body else None

    def login(self, role, email, password):
        return self.call("/auth/password", payload={"role": role, "email": email, "password": password})[1]["token"]

    def capture_pending(self):
        captured = {}

        def capture(settings, link):
            message = email_message(settings, link)
            self.assertEqual(message["To"], link["email"])
            url = next(line for line in message.get_content().splitlines() if line.startswith(settings.public_origin))
            self.assertIn("#token=", url)
            self.assertNotIn("?token=", url)
            captured[(link["email"], link["purpose"])] = url.split("#token=", 1)[1]

        with patch("app.email_links.send_link_email", side_effect=capture):
            for _ in range(10):
                with connect() as db:
                    run_email_delivery(db)
        return captured

    def test_recovery_and_verification_across_roles(self):
        if os.getenv("APP_ENV") != "development":
            self.skipTest("Run against the local development database server.")
        original = os.environ["DATABASE_URL"]
        database = f"chargelink_recovery_test_{uuid4().hex[:12]}"
        with psycopg.connect(original, autocommit=True) as manager:
            manager.execute(sql.SQL("CREATE DATABASE {} ").format(sql.Identifier(database)))
            try:
                config = {"DATABASE_URL": urlunsplit(urlsplit(original)._replace(path=f"/{database}")),
                          "JWT_SECRET": secrets.token_hex(32), "ACCOUNT_EMAIL_SECRET": secrets.token_hex(32),
                          "APP_PUBLIC_ORIGIN": "http://127.0.0.1:3000", "SMTP_HOST": "test-smtp.example.test",
                          "SMTP_PORT": "1025", "SMTP_FROM": "no-reply@chargelink.test", "SMTP_SECURITY": "none",
                          "SMTP_USERNAME": "", "SMTP_PASSWORD": ""}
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
                                self.fail("Isolated recovery API did not start.")
                            self.check_workflow()
                        finally:
                            server.terminate()
                            server.wait(timeout=15)
            finally:
                manager.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(database)))

    def check_workflow(self):
        password = "synthetic-original-password"
        replacement = "synthetic-replacement-password"
        emails = {role: f"recovery-{role}@example.test" for role in ("driver", "operator", "admin")}
        self.assertTrue(self.call("/auth/email/configuration")[1]["enabled"])
        driver = self.call("/auth/driver/signup", payload={"display_name": "Recovery Driver", "email": emails["driver"],
                          "password": password}, expected=201)[1]
        operator = self.call("/auth/operator/signup", payload={"display_name": "Recovery Operator", "company": "Synthetic",
                            "operator_type": "authorized", "email": emails["operator"], "password": password}, expected=201)[1]
        with connect() as db:
            provision_admin(db, email=emails["admin"], display_name="Recovery Admin", password=password)
        admin_token = self.login("admin", emails["admin"], password)
        tokens = {"driver": driver["token"], "operator": operator["token"], "admin": admin_token}

        for role, token in tokens.items():
            self.assertFalse(self.call("/auth/security", token=token)[1]["email_verified_at"])
            self.call("/auth/email/verification/request", token=token, method="POST", expected=202)
        self.call("/auth/email/verification/request", method="POST", expected=401)
        demo = self.login("driver", "driver@chargelink.test", "driver-demo-only")
        self.assertFalse(self.call("/auth/security", token=demo)[1]["email_verification_available"])
        self.call("/auth/email/verification/request", token=demo, method="POST", expected=409)

        with patch("app.email_links.send_link_email", side_effect=OSError("synthetic SMTP failure")):
            with connect() as db:
                run_email_delivery(db)
        with connect() as db:
            retry = db.execute("SELECT * FROM account_email_links WHERE attempts = 1").fetchone()
            self.assertIsNone(retry["sent_at"])
            self.assertTrue(db.execute("SELECT next_attempt_at > now() AS waiting FROM account_email_links WHERE id = %s",
                                       (retry["id"],)).fetchone()["waiting"])
            db.execute("UPDATE account_email_links SET next_attempt_at = now() WHERE id = %s", (retry["id"],))
        verified_links = self.capture_pending()
        self.assertEqual(len(verified_links), 3)

        for role, token in tokens.items():
            link = verified_links[(emails[role], "verify_email")]
            self.call("/auth/password/reset", payload={"token": link, "new_password": replacement}, expected=422)
            self.call("/auth/email/verification/confirm", payload={"token": link + "x"}, expected=422)
            self.call("/auth/email/verification/confirm", payload={"token": link}, expected=204)
            self.call("/auth/email/verification/confirm", payload={"token": link}, expected=422)
            self.assertTrue(self.call("/auth/security", token=token)[1]["email_verified_at"])

        for role in ("driver", "operator"):
            rows = self.call(f"/admin/accounts?role={role}&email_status=verified&q={emails[role]}", token=admin_token)[1]
            self.assertEqual([row["email"] for row in rows], [emails[role]])
            self.assertTrue(rows[0]["email_verified_at"])
            self.assertEqual(self.call(f"/admin/accounts?role={role}&email_status=unverified&q={emails[role]}", token=admin_token)[1], [])
        self.call("/admin/accounts?email_status=verified", token=tokens["driver"], expected=403)

        def request_reset(role, email):
            return self.call("/auth/password/reset/request", payload={"role": role, "email": email}, expected=202)[1]

        generic = request_reset("driver", "missing@example.test")
        self.assertEqual(generic, request_reset("driver", "driver@chargelink.test"))
        self.assertEqual(generic, request_reset("driver", emails["operator"]))
        second_sessions = {role: self.login(role, email, password) for role, email in emails.items()}
        for role, email in emails.items():
            self.assertEqual(generic, request_reset(role, email.upper()))
            self.assertEqual(generic, request_reset(role, email))
        reset_links = self.capture_pending()
        self.assertEqual(len(reset_links), 3)
        for role, email in emails.items():
            link = reset_links[(email, "reset_password")]
            self.call("/auth/email/verification/confirm", payload={"token": link}, expected=422)
            payload = {"token": link, "new_password": replacement}
            if role == "driver":
                with ThreadPoolExecutor(max_workers=2) as pool:
                    calls = [pool.submit(self.call, "/auth/password/reset", payload=payload, expected=(204, 422)) for _ in range(2)]
                    self.assertCountEqual([call.result()[0] for call in calls], [204, 422])
            else:
                self.call("/auth/password/reset", payload=payload, expected=204)
            self.call("/auth/password/reset", payload=payload, expected=422)
            for old_token in (tokens[role], second_sessions[role]):
                self.call("/auth/security", token=old_token, expected=401)
            self.call("/auth/password", payload={"role": role, "email": email, "password": password}, expected=401)
            tokens[role] = self.login(role, email, replacement)
            security = self.call("/auth/security", token=tokens[role])[1]
            self.assertTrue(security["password_changed_at"] and security["email_verified_at"])
            self.assertEqual(len(security["sessions"]), 1)

        # A password change invalidates an otherwise usable recovery link.
        with connect() as db:
            db.execute("UPDATE account_email_links SET created_at = now() - interval '2 hours' WHERE email = %s", (emails["driver"],))
        request_reset("driver", emails["driver"])
        link = self.capture_pending()[(emails["driver"], "reset_password")]
        self.call("/auth/password/change", token=tokens["driver"], payload={"current_password": replacement,
                  "new_password": "synthetic-third-password"})
        self.call("/auth/password/reset", payload={"token": link, "new_password": password}, expected=422)

        # Expired links and disabled accounts cannot reset credentials.
        with connect() as db:
            db.execute("UPDATE account_email_links SET created_at = now() - interval '2 hours' WHERE email = %s", (emails["operator"],))
        request_reset("operator", emails["operator"])
        expired = self.capture_pending()[(emails["operator"], "reset_password")]
        with connect() as db:
            db.execute("""
                UPDATE account_email_links SET created_at = now() - interval '2 hours', expires_at = now() - interval '1 hour'
                WHERE email = %s AND purpose = 'reset_password' AND consumed_at IS NULL
            """, (emails["operator"],))
        self.call("/auth/password/reset", payload={"token": expired, "new_password": password}, expected=422)
        with connect() as db:
            db.execute("UPDATE accounts SET disabled_at = now() WHERE email = %s", (emails["operator"],))
        self.assertEqual(generic, request_reset("operator", emails["operator"]))
        self.assertEqual(self.capture_pending(), {})
        with connect() as db:
            audit = db.execute("SELECT count(*) AS count FROM audit_log WHERE action = 'account_password_reset'").fetchone()
            self.assertEqual(audit["count"], 3)

    def test_mail_requires_explicit_safe_configuration(self):
        with patch.dict(os.environ, {"APP_ENV": "production", "SMTP_SECURITY": "none", "SMTP_HOST": "example.com",
                                     "SMTP_FROM": "mail@example.com", "APP_PUBLIC_ORIGIN": "https://app.example.com",
                                     "ACCOUNT_EMAIL_SECRET": "test-secret-material-with-enough-bytes"}):
            self.assertIsNone(mail_settings())


if __name__ == "__main__":
    unittest.main()
