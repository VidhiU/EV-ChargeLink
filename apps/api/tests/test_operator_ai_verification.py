import json
import os
import secrets
import socket
import time
import unittest
from base64 import b64encode
from io import BytesIO
from threading import Thread
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen
from uuid import uuid4

import psycopg
import uvicorn
from PIL import Image, ImageDraw
from psycopg import sql

from app.database import connect
from app.main import app
from app.migrate import migrate
from app.nvidia_document_review import DocumentObservation
from app.operator_document_ai import process_operator_document
from app.seed import seed
from app.verification import run_verification


def sample(label):
    image = Image.new("RGB", (700, 400), "white")
    ImageDraw.Draw(image).text((30, 30), "SYNTHETIC SAMPLE\n" + label, fill="black", font_size=30)
    stream = BytesIO()
    image.save(stream, "JPEG")
    return {"filename": label + ".jpg", "base64": b64encode(stream.getvalue()).decode()}


def station(name, coordinate, photo=None):
    return {"station": {"name": name, "station_type": "authorized", "address": "Synthetic Test Road, Pune",
                        "public_area": "Pune", "latitude": coordinate, "longitude": 74.04},
            "chargers": [{"charger_type": "DC", "connector_type": "CCS2", "power_kw": 30, "price_per_hour_paise": 45000,
                          "documents": [{"document_type": "charger_photo", **photo}] if photo else [],
                          "schedule": [{"weekday": 0, "opens_at": "08:00", "closes_at": "20:00"}]}]}


def observation(kind, *, matching=True):
    fields = ["business_name"] if kind == "business_registration" else ["contact_name"]
    if kind == "property_permission":
        fields.append("station_address")
    identifier = "cin" if kind == "business_registration" else "pan"
    return DocumentObservation.model_validate({"detected_type": kind, "readability": "clear", "visual_review": "uncertain",
        "expiry": "appears_current", "method": "ocr_and_text_model",
        "field_checks": [{"field": field, "outcome": "match" if matching else "possible_mismatch"} for field in fields],
        "identifier_checks": [{"kind": identifier, "outcome": "format_ok" if matching else "invalid_format"}]})


class OperatorAIWorkflowTests(unittest.TestCase):
    def call(self, path, token=None, payload=None, expected=200):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        if payload is not None:
            headers["Content-Type"] = "application/json"
        request = Request(self.url + path, headers=headers, data=json.dumps(payload).encode() if payload is not None else None)
        try:
            response = urlopen(request, timeout=10)
        except HTTPError as error:
            response = error
        with response:
            body = response.read()
            self.assertEqual(response.status, expected, f"{path}: {body.decode()}")
            return json.loads(body) if body else None

    def test_automatic_operator_approval(self):
        original = os.environ["DATABASE_URL"]
        database = f"chargelink_operator_ai_{uuid4().hex[:12]}"
        with psycopg.connect(original, autocommit=True) as manager:
            manager.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
            try:
                with patch.dict(os.environ, {"DATABASE_URL": urlunsplit(urlsplit(original)._replace(path=f"/{database}")),
                    "JWT_SECRET": secrets.token_hex(32), "NVIDIA_API_KEY": "synthetic-key",
                    "OPERATOR_DOCUMENT_VERIFICATION": "automatic"}):
                    migrate()
                    seed()
                    with socket.socket() as sock:
                        sock.bind(("127.0.0.1", 0))
                        self.url = f"http://127.0.0.1:{sock.getsockname()[1]}/api/v1"
                        server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level="warning"))
                        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
                        thread.start()
                        try:
                            for _ in range(50):
                                if server.started:
                                    break
                                time.sleep(.1)
                            self.assertTrue(server.started)
                            self.check_workflow()
                        finally:
                            server.should_exit = True
                            thread.join(10)
            finally:
                manager.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(database)))

    def check_workflow(self):
        tokens = {role: self.call("/auth/password", payload={"role": role, "email": f"{role}@chargelink.test",
                    "password": f"{role}-demo-only"})["token"] for role in ("operator", "admin", "driver")}
        operator, admin, driver = (tokens[role] for role in ("operator", "admin", "driver"))
        docs = self.call("/operator/documents", operator)
        self.assertEqual(docs["policy"]["required_documents"], ["business_registration", "signatory_id"])
        self.call("/operator/stations", operator, station("Missing documents", 18.71), expected=409)
        self.call("/operator/documents/business_registration", operator, sample("no consent"), expected=422)

        def upload(token, kind, label):
            return self.call(f"/operator/documents/{kind}", token,
                             {**sample(label), "synthetic_confirmed": True}, expected=201)

        upload(operator, "business_registration", "company")
        upload(operator, "signatory_id", "signatory")
        photo = sample("charger sample")
        first = self.call("/operator/stations", operator, station("First automatic station", 18.71, photo), expected=201)["id"]
        with connect() as db:
            run_verification(db)
        self.assertEqual(next(row for row in self.call("/operator/stations", operator) if row["id"] == first)["approval_status"], "submitted")
        with patch("app.nvidia_document_review.review_document", side_effect=lambda content, pages, key, kind, submitted: (observation(kind), {})) as provider:
            with connect() as db:
                self.assertTrue(process_operator_document(db))
                self.assertTrue(process_operator_document(db))
                self.assertFalse(process_operator_document(db))
                run_verification(db)
                run_verification(db)
            self.assertEqual(provider.call_count, 2)
        approved = next(row for row in self.call("/operator/stations", operator) if row["id"] == first)
        self.assertEqual((approved["approval_status"], approved["approval_actor"], approved["chargers"][0]["approval_status"]), ("approved", "ai", "approved"))
        self.assertIn(first, {row["id"] for row in self.call("/driver/stations", driver)})
        self.assertEqual({row["ai_status"] for row in self.call("/operator/documents", operator)["documents"]}, {"pass"})

        duplicate = self.call("/operator/stations", operator, station("Second station with duplicate charger", 18.74, photo), expected=201)["id"]
        with connect() as db:
            self.assertFalse(process_operator_document(db))
            run_verification(db)
            run_verification(db)
        second = next(row for row in self.call("/operator/stations", operator) if row["id"] == duplicate)
        self.assertEqual(second["approval_status"], "approved")
        self.assertEqual(second["chargers"][0]["approval_status"], "submitted")
        self.assertNotIn(duplicate, {row["id"] for row in self.call("/driver/stations", driver)})
        queue = self.call("/admin/reviews", admin)
        self.assertTrue(any(any(check["outcome"] == "duplicate" for check in item["checks"]) for item in queue))

        upload(operator, "business_registration", "incorrect business")
        flagged = self.call("/operator/stations", operator, station("AI flagged station", 18.77), expected=201)["id"]
        with patch("app.nvidia_document_review.review_document", return_value=(observation("business_registration", matching=False), {})):
            with connect() as db:
                self.assertTrue(process_operator_document(db))
                run_verification(db)
                run_verification(db)
        rejected = next(row for row in self.call("/operator/stations", operator) if row["id"] == flagged)
        self.assertEqual(rejected["verification_outcome"], "manual")
        self.assertNotIn(flagged, {row["id"] for row in self.call("/driver/stations", driver)})
        self.assertTrue(any("possible mismatch" in finding for item in self.call(f"/operator/stations/{flagged}/evidence", operator) for finding in item["findings"]))
        queue = self.call("/admin/reviews", admin)
        for item in [item for item in queue if item["name"].startswith("AI flagged station")]:
            self.call(f"/admin/reviews/{item['target']}/{item['id']}", admin, {"action": "approve", "reason": "Synthetic manual review"}, expected=204)
        self.assertIn(flagged, {row["id"] for row in self.call("/driver/stations", driver)})

        private = self.call("/auth/operator/signup", payload={"display_name": "Sample Host", "company": "Sample Private Host",
            "operator_type": "private", "email": "host@example.test", "password": "demo-password-only"}, expected=201)["token"]
        self.assertEqual(self.call("/operator/documents", private)["policy"]["required_documents"], ["identity_proof", "property_permission"])
        upload(private, "identity_proof", "host identity")
        upload(private, "property_permission", "host permission")
        layout = station("Host station", 18.81)
        layout["station"]["station_type"] = "private"
        host = self.call("/operator/stations", private, layout, expected=201)["id"]
        with patch("app.nvidia_document_review.review_document", side_effect=lambda content, pages, key, kind, submitted: (observation(kind), {"pan": "ZZZPA1234Z"})):
            with connect() as db:
                self.assertTrue(process_operator_document(db))
                self.assertTrue(process_operator_document(db))
                run_verification(db)
                run_verification(db)
        self.assertEqual(next(row for row in self.call("/operator/stations", private) if row["id"] == host)["approval_status"], "approved")
        upload(private, "property_permission", "different host identifier")
        layout = station("Host identifier mismatch", 18.84)
        layout["station"]["station_type"] = "private"
        other = self.call("/operator/stations", private, layout, expected=201)["id"]
        with patch("app.nvidia_document_review.review_document", return_value=(observation("property_permission"), {"pan": "ZZZPA5432Z"})):
            with connect() as db:
                self.assertTrue(process_operator_document(db))
                run_verification(db)
                run_verification(db)
        self.assertEqual(next(row for row in self.call("/operator/stations", private) if row["id"] == other)["verification_outcome"], "manual")


if __name__ == "__main__":
    unittest.main()
