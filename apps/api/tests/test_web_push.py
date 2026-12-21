import json
import os
import secrets
import socket
import subprocess
import sys
import time
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen
from uuid import uuid4

import psycopg
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from psycopg import sql
from pydantic import ValidationError

from app.database import connect
from app.auth import token_digest
from app.events import notify
from app.migrate import migrate
from app.push import (PushSubscriptionInput, encode_base64, push_payload, push_settings, retry_delay, run_push_delivery,
                      send_push, valid_endpoint)
from app.seed import seed


def private_key() -> str:
    key = ec.generate_private_key(ec.SECP256R1())
    return encode_base64(key.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.TraditionalOpenSSL,
                                          serialization.NoEncryption()))


def subscription(endpoint: str) -> dict:
    key = ec.generate_private_key(ec.SECP256R1()).public_key()
    return {"endpoint": endpoint, "keys": {"p256dh": encode_base64(key.public_bytes(serialization.Encoding.X962,
             serialization.PublicFormat.UncompressedPoint)), "auth": encode_base64(secrets.token_bytes(16))}}


class PushUnitTests(unittest.TestCase):
    def test_endpoint_and_encryption_key_validation(self):
        for host in ("fcm.googleapis.com", "updates.push.services.mozilla.com", "web.push.apple.com", "wns2-db5p.notify.windows.com"):
            self.assertTrue(valid_endpoint(f"https://{host}/test-subscription"))
        for endpoint in ("http://fcm.googleapis.com/abc", "https://127.0.0.1/abc", "https://fcm.googleapis.com.evil.test/abc",
                         "https://user@fcm.googleapis.com/abc", "https://fcm.googleapis.com:8000/abc", "https://fcm.googleapis.com/abc#fragment"):
            self.assertFalse(valid_endpoint(endpoint))
        data = subscription("https://fcm.googleapis.com/test-subscription")
        self.assertEqual(PushSubscriptionInput.model_validate(data).endpoint, data["endpoint"])
        with self.assertRaises(ValidationError):
            PushSubscriptionInput.model_validate({**data, "keys": {**data["keys"], "auth": "abcd"}})

    def test_signed_encrypted_transport_and_retry(self):
        with patch.dict(os.environ, {"WEB_PUSH_PRIVATE_KEY": "", "WEB_PUSH_SUBJECT": ""}):
            self.assertIsNone(push_settings())
        with patch.dict(os.environ, {"WEB_PUSH_PRIVATE_KEY": private_key(), "WEB_PUSH_SUBJECT": "mailto:test@example.com"}):
            settings = push_settings()
            self.assertIsNotNone(settings)
        data = subscription("https://fcm.googleapis.com/test-subscription")
        row = {"notification_id": uuid4(), "event_key": "cancel:fixture", "endpoint": data["endpoint"],
               "p256dh": data["keys"]["p256dh"], "auth_secret": data["keys"]["auth"], "message": "Private cancellation detail"}
        response = Mock(status_code=201, text="", headers={}, reason="Created")
        with patch("requests.Session.post", return_value=response) as post:
            self.assertEqual(send_push(row, settings), (201, None))
        headers = {name.lower(): value for name, value in post.call_args.kwargs["headers"].items()}
        self.assertIn("vapid", headers["authorization"].lower())
        self.assertEqual(headers["content-encoding"], "aes128gcm")
        self.assertFalse(post.call_args.kwargs["allow_redirects"])
        self.assertNotIn(b"Open ChargeLink", post.call_args.kwargs["data"])
        self.assertNotIn("Private cancellation detail", push_payload(row))
        self.assertEqual(retry_delay("120", 1), 120)
        self.assertEqual(retry_delay("invalid", 2), 60)


class PushIntegrationTests(unittest.TestCase):
    def call(self, path, token=None, data=None, method="GET", expected=200):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = Request(self.base + path, headers=headers, method=method, data=json.dumps(data).encode() if data is not None else None)
        try:
            response = urlopen(request, timeout=10)
        except HTTPError as error:
            response = error
        with response:
            self.assertEqual(response.status, expected, f"Unexpected response for {path}")
            body = response.read()
            return json.loads(body) if body else None

    def test_registration_delivery_retry_and_revocation(self):
        if os.getenv("APP_ENV") != "development":
            self.skipTest("Run with the local PostgreSQL development database.")
        original = os.environ["DATABASE_URL"]
        database = f"chargelink_push_test_{uuid4().hex[:12]}"
        with psycopg.connect(original, autocommit=True) as manager:
            manager.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
            try:
                url = urlsplit(original)
                settings = {"DATABASE_URL": urlunsplit(url._replace(path=f"/{database}")), "JWT_SECRET": secrets.token_hex(32),
                            "WEB_PUSH_PRIVATE_KEY": private_key(), "WEB_PUSH_SUBJECT": "mailto:test@example.com"}
                with patch.dict(os.environ, settings):
                    migrate()
                    seed()
                    with socket.socket() as sock:
                        sock.bind(("127.0.0.1", 0))
                        port = sock.getsockname()[1]
                    self.base = f"http://127.0.0.1:{port}/api/v1"
                    with subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                                           "--port", str(port), "--no-access-log"], stdout=subprocess.DEVNULL) as server:
                        try:
                            for _ in range(50):
                                try:
                                    with urlopen(f"http://127.0.0.1:{port}/health", timeout=1) as response:
                                        if response.status == 200:
                                            break
                                except URLError:
                                    time.sleep(0.1)
                            else:
                                self.fail("Isolated API did not start.")
                            self.check_roles()
                        finally:
                            server.terminate()
                            server.wait(timeout=15)
            finally:
                manager.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(database)))

    def check_roles(self):
        from uuid import UUID
        accounts = {role: self.call("/auth/password", data={"role": role, "email": f"{role}@chargelink.test",
                                                          "password": f"{role}-demo-only"}, method="POST")
                    for role in ("driver", "operator", "admin")}
        path = "/notifications/push"
        self.call(path + "/configuration", expected=401)
        payloads = {role: subscription(f"https://fcm.googleapis.com/fcm/send/synthetic-{role}-{uuid4().hex}") for role in accounts}
        for role, account in accounts.items():
            token = account["token"]
            config = self.call(path + "/configuration", token)
            self.assertEqual(config, {"public_key": push_settings().public_key})
            self.call(path + "/subscription", token, payloads[role], method="PUT", expected=204)
            self.assertEqual(self.call(path + "/status", token, {"endpoint": payloads[role]["endpoint"]}, method="POST"), {"subscribed": True})
        admin, driver, operator = (accounts[role]["token"] for role in ("admin", "driver", "operator"))
        self.call(path + "/subscription", admin, payloads["driver"], method="PUT", expected=409)
        self.call(path + "/subscription", admin, {"endpoint": payloads["driver"]["endpoint"]}, method="DELETE", expected=204)
        self.assertTrue(self.call(path + "/status", driver, {"endpoint": payloads["driver"]["endpoint"]}, method="POST")["subscribed"])

        with connect() as db:
            for role, account in accounts.items():
                for _ in range(2):
                    notify(db, UUID(account["account"]["id"]), f"confirmed:{role}", "Synthetic notification")
            self.assertEqual(db.execute("SELECT count(*) AS count FROM notifications").fetchone()["count"], 3)
            self.assertEqual(db.execute("SELECT count(*) AS count FROM push_deliveries").fetchone()["count"], 3)
        with patch("app.push.send_push", return_value=(201, None)) as transport:
            for _ in range(3):
                with connect() as db:
                    run_push_delivery(db)
            self.assertEqual(transport.call_count, 3)
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS count FROM push_deliveries WHERE status = 'sent'").fetchone()["count"], 3)
            notify(db, UUID(accounts["driver"]["account"]["id"]), "reminder:retry", "Synthetic reminder")
        with patch("app.push.send_push", return_value=(503, "120")):
            with connect() as db:
                run_push_delivery(db)
        with connect() as db:
            pending = db.execute("SELECT * FROM push_deliveries WHERE status = 'pending'").fetchone()
            self.assertEqual(pending["attempts"], 1)
            self.assertEqual(pending["last_http_status"], 503)
            self.assertGreater(db.execute("SELECT extract(epoch FROM %s - now()) AS seconds", (pending["available_at"],)).fetchone()["seconds"], 100)
            db.execute("UPDATE push_deliveries SET available_at = now() WHERE status = 'pending'")
        with patch("app.push.send_push", return_value=(410, None)):
            with connect() as db:
                run_push_delivery(db)
        self.assertFalse(self.call(path + "/status", driver, {"endpoint": payloads["driver"]["endpoint"]}, method="POST")["subscribed"])
        self.assertEqual(len(self.call("/notifications", driver)), 2)
        fresh = subscription(f"https://fcm.googleapis.com/fcm/send/synthetic-renew-{uuid4().hex}")
        self.call(path + "/subscription", driver, fresh, method="PUT", expected=204)
        newer = self.call("/auth/password", data={"role": "driver", "email": "driver@chargelink.test",
                                                   "password": "driver-demo-only"}, method="POST")["token"]
        self.call(path + "/subscription", newer, fresh, method="PUT", expected=204)
        self.assertFalse(self.call(path + "/status", driver, {"endpoint": fresh["endpoint"]}, method="POST")["subscribed"])
        self.assertTrue(self.call(path + "/status", newer, {"endpoint": fresh["endpoint"]}, method="POST")["subscribed"])
        with connect() as db:
            notify(db, UUID(accounts["driver"]["account"]["id"]), "reminder:expired-session", "Synthetic reminder")
            db.execute("UPDATE auth_sessions SET expires_at = now() - interval '1 second' WHERE token_hash = %s", (token_digest(newer),))
        with patch("app.push.send_push") as transport:
            with connect() as db:
                run_push_delivery(db)
            transport.assert_not_called()
        with connect() as db:
            notify(db, UUID(accounts["operator"]["account"]["id"]), "listing:logout", "Synthetic listing alert")
        self.call("/auth/session", operator, method="DELETE", expected=204)
        with connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS count FROM push_subscriptions").fetchone()["count"], 1)
            self.assertEqual(db.execute("SELECT count(*) AS count FROM push_deliveries WHERE status = 'pending'").fetchone()["count"], 0)
        self.call(path + "/subscription", admin, {"endpoint": payloads["admin"]["endpoint"]}, method="DELETE", expected=204)


if __name__ == "__main__":
    unittest.main()
