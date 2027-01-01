import json
import os
import secrets
import socket
import time
import unittest
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from threading import Event, Thread
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen
from uuid import uuid4

import psycopg
import requests
import uvicorn
from PIL import Image, ImageDraw
from psycopg import sql

from app.database import connect
from app.document_identifiers import ExtractedIdentifier, check_identifiers, compare_identity_evidence, fingerprint_identifiers
from app.main import app
from app.migrate import migrate
from app.nvidia_document_review import ENDPOINT, MODEL
from app.seed import seed
from app.verification import run_verification


def sample(label):
    image = Image.new("RGB", (640, 460), "white")
    ImageDraw.Draw(image).text((30, 30), f"SYNTHETIC DEMO SAMPLE\n{label}", fill="black", font_size=30)
    metadata = Image.Exif()
    metadata[0x010E] = "Private metadata fixture"
    output = BytesIO()
    image.save(output, "JPEG", exif=metadata)
    return {"filename": f"{label}.jpg", "base64": b64encode(output.getvalue()).decode()}


def pdf_sample(*pages):
    images = []
    for text in pages:
        image = Image.new("RGB", (750, 520), "white")
        if text:
            ImageDraw.Draw(image).text((35, 45), text, fill="black", font_size=34)
        images.append(image)
    output = BytesIO()
    images[0].save(output, "PDF", save_all=True, append_images=images[1:])
    return {"filename": "synthetic-scan.pdf", "base64": b64encode(output.getvalue()).decode()}


class DocumentAITests(unittest.TestCase):
    def call(self, path, token=None, payload=None, expected=200, *, method=None):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        if payload is not None:
            headers["Content-Type"] = "application/json"
        request = Request(self.url + path, headers=headers, data=json.dumps(payload).encode() if payload is not None else None,
                          method=method)
        try:
            response = urlopen(request, timeout=10)
        except HTTPError as exc:
            response = exc
        with response:
            self.assertEqual(response.status, expected, path)
            body = response.read()
            return json.loads(body) if body else None

    def test_admin_review_of_captured_synthetic_evidence(self):
        if os.getenv("APP_ENV") != "development":
            self.skipTest("Run with the local development database server.")
        original = os.environ["DATABASE_URL"]
        database = f"chargelink_document_ai_{uuid4().hex[:12]}"
        with psycopg.connect(original, autocommit=True) as manager:
            manager.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
            try:
                with patch.dict(os.environ, {"DATABASE_URL": urlunsplit(urlsplit(original)._replace(path=f"/{database}")),
                                             "OPERATOR_DOCUMENT_VERIFICATION": "fixture",
                                             "JWT_SECRET": secrets.token_hex(32), "NVIDIA_API_KEY": ""}):
                    migrate()
                    seed()
                    with socket.socket() as listener:
                        listener.bind(("127.0.0.1", 0))
                        self.url = f"http://127.0.0.1:{listener.getsockname()[1]}/api/v1"
                        server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level="warning"))
                        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
                        thread.start()
                        try:
                            for _ in range(50):
                                if server.started:
                                    break
                                time.sleep(0.1)
                            self.assertTrue(server.started)
                            self.check_review_workflow()
                        finally:
                            server.should_exit = True
                            thread.join(10)
            finally:
                manager.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(database)))

    def test_identifier_formats_from_synthetic_labels(self):
        registrations = {"cin": "U12345MH2099PTC000001", "gstin": "27ZZZCF1234Z1Z1", "udyam": "UDYAM-MH-99-0000001"}
        candidates = [ExtractedIdentifier(kind=kind, subject="business", value=value) for kind, value in registrations.items()]
        checks, _ = check_identifiers("business_registration", True, candidates, ["\n".join(registrations.values())])
        self.assertEqual({check.kind: check.outcome for check in checks}, dict.fromkeys(registrations, "format_ok"))
        for value, page, outcome in (
            ("XXXX XXXX 9876", "Aadhaar: XXXX XXXX 9876", "masked"),
            ("1234 5678 901", "Aadhaar: 1234 5678 901", "invalid_format"),
            ("1234 5678 9012", "Aadhaar: 1234 5678 9012", "invalid_format"),
            ("1234 5678 9012", "Aadhaar: Field unreadable", "uncertain"),
            (None, "Aadhaar:", "missing"),
        ):
            with self.subTest(outcome=outcome):
                candidate = ExtractedIdentifier(kind="aadhaar", subject="holder", value=value)
                checks, usable = check_identifiers("identity_proof", True, [candidate], [page])
                self.assertEqual([(check.kind, check.outcome) for check in checks], [("aadhaar", outcome)])
                self.assertEqual(usable, {})
        checks, _ = check_identifiers("identity_proof", True, [], ["Identity card"])
        self.assertEqual(checks[0].outcome, "missing")
        checks, _ = check_identifiers("identity_proof", False, [], [])
        self.assertEqual(checks[0].outcome, "uncertain")

        invalid_pan = ExtractedIdentifier(kind="pan", subject="holder", value="ZZZXI1234Z")
        checks, _ = check_identifiers("identity_proof", True, [invalid_pan], ["PAN: ZZZXI1234Z"])
        self.assertEqual(checks[0].outcome, "invalid_format")
        checks, usable = check_identifiers("property_permission", True, [invalid_pan], ["Owner PAN: ZZZXI1234Z"])
        self.assertEqual((checks, usable), ([], {}))

        shared = fingerprint_identifiers(b"synthetic-comparison-scope", {"pan": "ZZZPI1234Z"})
        comparison = compare_identity_evidence(shared["values"], shared["values"])
        self.assertEqual([(check.kind, check.outcome) for check in comparison], [("pan", "match")])

    def check_review_workflow(self):
        tokens = {role: self.call("/auth/password", payload={"role": role, "email": f"{role}@chargelink.test",
                                                           "password": f"{role}-demo-only"})["token"]
                  for role in ("operator", "admin", "driver")}
        operator, admin = tokens["operator"], tokens["admin"]
        documents = "/operator/documents/business_registration"
        original = self.call(documents, operator, sample("Original registration"), expected=201)
        blank = BytesIO()
        Image.new("RGB", (640, 460), "white").save(blank, "PNG")
        setup = {"station": {"name": "NVIDIA document review fixture", "station_type": "authorized",
                            "address": "Synthetic address", "public_area": "Synthetic area", "latitude": 18.71, "longitude": 74.05,
                            "documents": [{"document_type": "setup_photo", **sample("Charging setup")},
                                          {"document_type": "installation_photo", "filename": "fixture.txt",
                                           "base64": b64encode(b"CHARGELINK DEMO: PASS\nNvidia-review").decode()}]},
                 "chargers": [{"charger_type": "DC", "connector_type": "CCS2", "power_kw": 30, "price_per_hour_paise": 45000,
                               "documents": [{"document_type": "charger_photo", "filename": "blank.png",
                                              "base64": b64encode(blank.getvalue()).decode()}],
                               "schedule": [{"weekday": 0, "opens_at": "08:00", "closes_at": "20:00"}]}]}
        station_id = self.call("/operator/stations", operator, setup, expected=201)["id"]
        replacement = self.call(documents, operator, sample("Replacement registration"), expected=201)
        for _ in range(2):
            with connect() as db:
                run_verification(db)
        queue = self.call("/admin/reviews", admin)
        review = next(item for item in queue if item["name"] == setup["station"]["name"])
        path = f"/admin/reviews/station/{review['id']}/document-ai"
        check = {"source": "profile", "document_id": original["id"], "synthetic_confirmed": True}
        disabled = self.call(path, admin)
        self.assertEqual((disabled["availability"], disabled["reviews"]), ("disabled", []))
        self.assertEqual(disabled["submitted_details"]["station_address"], setup["station"]["address"])
        self.call(path, admin, check, expected=503)
        self.call(path, expected=401)
        for role in ("driver", "operator"):
            self.call(path, tokens[role], expected=403)
            self.call(path, tokens[role], check, expected=403)

        provider_entered, provider_finish = Event(), Event()
        returned = {"detected_type": "business_registration", "expiry_date": "2000-01-01"}

        def provider(url, *, headers, json, timeout, allow_redirects):
            self.assertEqual(url, ENDPOINT)
            self.assertEqual(headers["Authorization"], "Bearer synthetic-key")
            self.assertEqual(json["model"], MODEL)
            self.assertEqual(timeout, (5, 25))
            self.assertFalse(allow_redirects)
            text = json["messages"][1]["content"]
            self.assertIsInstance(text, str)
            self.assertIn("SYNTHETIC DEMO SAMPLE", text)
            self.assertNotIn("Private metadata fixture", text)
            self.assertNotIn("image_url", str(json))
            provider_entered.set()
            self.assertTrue(provider_finish.wait(5))
            return Mock(status_code=200, json=lambda: {"choices": [{"finish_reason": "stop", "message": {
                "content": response_json, "reasoning_content": "anything from the provider stays out of the response"}}]})

        response_json = json.dumps(returned)
        with patch.dict(os.environ, {"NVIDIA_API_KEY": "synthetic-key"}), patch("app.nvidia_document_review.requests.post") as post:
            self.assertEqual(self.call(path, admin)["availability"], "ready")
            self.call(path, admin, {**check, "synthetic_confirmed": False}, expected=422)
            self.call(path, admin, {**check, "document_id": replacement["id"]}, expected=404)
            text_sample = next(doc for doc in review["documents"] if doc["document_type"] == "installation_photo")
            self.call(path, admin, {**check, "source": "listing", "document_id": text_sample["id"]}, expected=422)

            charger = next(item for item in queue if item["target"] == "charger" and item["name"].startswith(review["name"]))
            blank_result = self.call(f"/admin/reviews/charger/{charger['id']}/document-ai", admin, {
                **check, "source": "listing", "document_id": charger["documents"][0]["id"]})
            self.assertEqual((blank_result["status"], blank_result["model"]), ("completed", "tesseract"))
            self.assertEqual((blank_result["observation"]["method"], blank_result["observation"]["detected_type"]),
                             ("ocr_only", "unclear"))
            post.assert_not_called()

            post.side_effect = requests.Timeout
            failed = self.call(path, admin, check)
            self.assertEqual((failed["status"], failed["failure"], failed["retryable"]), ("failed", "timeout", True))
            post.side_effect = provider
            with ThreadPoolExecutor(max_workers=1) as executor:
                pending = executor.submit(self.call, path, admin, check)
                try:
                    self.assertTrue(provider_entered.wait(5))
                    self.assertEqual(self.call(path, admin, check)["status"], "running")
                finally:
                    provider_finish.set()
                success = pending.result(5)
            self.assertEqual(success["status"], "completed")
            observation = success["observation"]
            self.assertEqual((observation["detected_type"], observation["visual_review"], observation["expiry"], observation["method"]),
                             ("business_registration", "uncertain", "appears_expired", "ocr_and_text_model"))
            self.assertIn(observation["readability"], ("clear", "partial"))
            self.assertEqual(self.call(path, admin, check), success)
            self.assertEqual(post.call_count, 2)

            listing_sample = next(doc for doc in review["documents"] if doc["document_type"] == "setup_photo")
            response_json = json.dumps({**returned, "unrequested_text": "ignored private output"})
            invalid = self.call(path, admin, {**check, "source": "listing", "document_id": listing_sample["id"]})
            self.assertEqual((invalid["status"], invalid["failure"], invalid["observation"]), ("failed", "invalid_result", None))
            self.assertEqual(len(self.call(path, admin)["reviews"]), 2)
            operator_evidence = self.call(f"/operator/stations/{station_id}/evidence", operator)
            self.assertNotIn("ocr_and_text_model", json.dumps(operator_evidence))
            self.assertTrue(any(item["id"] == review["id"] and item["status"] == review["status"]
                                for item in self.call("/admin/reviews", admin)))
            audit = self.call(f"/admin/audit/history?target_id={review['id']}", admin)
            finished = [entry for entry in audit["entries"] if entry["action"] == "nvidia_document_review_finished"]
            self.assertEqual([row["data"]["outcome"] for row in finished], ["failed", "completed", "failed"])
            self.assertTrue(all(row["data"]["model"] == MODEL for row in finished))
            self.assertNotIn("unrequested_text", json.dumps(audit))
            self.assertNotIn("SYNTHETIC DEMO SAMPLE", json.dumps(audit))
            self.check_pdf_workflow(operator, admin)
            self.check_submitted_details_workflow(admin)
            self.check_cross_document_identifiers(admin)

    def check_pdf_workflow(self, operator, admin):
        registration = self.call("/operator/documents/business_registration", operator, pdf_sample(
            "SYNTHETIC SAMPLE\nBusiness Registration Certificate", "", "Expiry date: 2099-12-31"), expected=201)
        long_pdf = self.call("/operator/documents/signatory_id", operator, pdf_sample(*["SYNTHETIC PAGE"] * 6), expected=201)
        malformed = {"document_type": "setup_photo", "filename": "broken.pdf", "base64": b64encode(b"%PDF-1.7\nbroken").decode()}
        station = {"name": "PDF document review fixture", "station_type": "authorized", "address": "Synthetic address",
                   "public_area": "Synthetic area", "latitude": 18.73, "longitude": 74.09, "documents": [malformed]}
        charger = {"charger_type": "DC", "connector_type": "CCS2", "power_kw": 30, "price_per_hour_paise": 45000,
                   "schedule": [{"weekday": 0, "opens_at": "08:00", "closes_at": "20:00"}]}
        self.call("/operator/stations", operator, {"station": station, "chargers": [charger]}, expected=201)
        for _ in range(2):
            with connect() as db:
                run_verification(db)
        review = next(item for item in self.call("/admin/reviews", admin) if item["name"] == station["name"])
        path = f"/admin/reviews/station/{review['id']}/document-ai"
        check = {"source": "profile", "synthetic_confirmed": True}
        with patch("app.nvidia_document_review.requests.post") as post:
            invalid = self.call(path, admin, {**check, "source": "listing", "document_id": review["documents"][0]["id"]}, expected=422)
            self.assertIn("readable PDF", invalid["detail"])
            over_limit = self.call(path, admin, {**check, "document_id": long_pdf["id"]}, expected=422)
            self.assertIn("1 to 5 pages", over_limit["detail"])
            post.assert_not_called()

            observation_json = json.dumps({"detected_type": "business_registration", "expiry_date": "2099-12-31"})
            post.return_value = Mock(status_code=200, json=lambda: {"choices": [{"finish_reason": "stop",
                                      "message": {"content": observation_json}}]})
            result = self.call(path, admin, {**check, "document_id": registration["id"]})
            observation = result["observation"]
            self.assertEqual((result["status"], observation["pdf_pages"], observation["pdf_pages_with_text"]), ("completed", 3, 2))
            self.assertEqual((observation["detected_type"], observation["expiry"]), ("business_registration", "appears_current"))
            self.assertEqual(observation["readability"], "partial")
            post.assert_called_once()
            messages = post.call_args.kwargs["json"]["messages"]
            pages = json.loads(messages[1]["content"])["pages"]
            self.assertEqual([page["page"] for page in pages], [1, 3])
            self.assertIn("Business Registration", pages[0]["ocr_text"])
            self.assertIn("2099-12-31", pages[1]["ocr_text"])
            self.assertEqual(self.call(path, admin)["reviews"][0]["observation"], observation)
            events = self.call(f"/admin/audit/history?target_id={review['id']}", admin)["entries"]
            completed = next(entry for entry in events if entry["action"] == "nvidia_document_review_finished")
            self.assertEqual(completed["data"]["observation"]["pdf_pages_with_text"], 2)
            self.assertNotIn("2099-12-31", json.dumps(completed))

    def check_submitted_details_workflow(self, admin):
        original_profile = {"display_name": "Fable Operator", "company": "Example Garden Host",
                            "payout_destination": "demo_wallet"}
        operator = self.call("/auth/operator/signup", payload={**original_profile, "operator_type": "private",
            "email": "comparison-host@chargelink.test", "password": "comparison-demo-only", "phone": "+919000001731"},
            expected=201)["token"]
        site = "28 Sample Road, Pune 411001"
        conflicting_site = "82 Sample Road, Pune 411001"
        documents = {
            "property_permission": pdf_sample("SYNTHETIC PERMISSION\nGrantee: Fable Operator",
                                              "Property: 28 Sample Rd, Pune 411001"),
            "utility_bill": sample("Utility Bill\nService: 82 Sample Road, Pune 411001"),
            "identity_proof": sample("Identity proof\nHolder: Fictional Reviewer"),
        }
        ids = {kind: self.call(f"/operator/documents/{kind}", operator, proof, expected=201)["id"]
               for kind, proof in documents.items()}
        station = {"name": "Synthetic comparison site", "station_type": "private", "address": site,
                   "public_area": "Synthetic area", "latitude": 18.68, "longitude": 74.08}
        charger = {"charger_type": "AC", "connector_type": "Type 2", "power_kw": 11, "price_per_hour_paise": 22000,
                   "schedule": [{"weekday": 1, "opens_at": "08:00", "closes_at": "20:00"}]}
        self.call("/operator/stations", operator, {"station": station, "chargers": [charger]}, expected=201)
        self.call("/operator/profile", operator, {**original_profile, "display_name": "Updated Contact", "company": "Updated Host"},
                  expected=204, method="PATCH")
        for _ in range(2):
            with connect() as db:
                run_verification(db)
        queue = self.call("/admin/reviews", admin)
        review = next(item for item in queue if item["name"] == station["name"])
        path = f"/admin/reviews/station/{review['id']}/document-ai"
        snapshot = self.call(path, admin)["submitted_details"]
        self.assertEqual(snapshot, {"business_name": "Example Garden Host", "contact_name": "Fable Operator", "station_address": site})
        charger_review = next(item for item in queue if item["target"] == "charger" and item["name"].startswith(station["name"]))
        self.assertEqual(self.call(f"/admin/reviews/charger/{charger_review['id']}/document-ai", admin)["submitted_details"], snapshot)

        with patch("app.nvidia_document_review.requests.post") as post:
            def review_document(kind, **fields):
                response_json = json.dumps({"detected_type": kind, "expiry_date": None, **fields})
                post.return_value = Mock(status_code=200, json=lambda: {"choices": [{"finish_reason": "stop",
                                          "message": {"content": response_json}}]})
                return self.call(path, admin, {"source": "profile", "document_id": ids[kind], "synthetic_confirmed": True})

            permission = review_document("property_permission", document_name="Fable Operator", site_address="28 Sample Rd, Pune 411001")
            self.assertEqual(permission["observation"]["field_checks"], [
                {"field": "contact_name", "outcome": "match"}, {"field": "station_address", "outcome": "match"}])
            messages = json.dumps(post.call_args.kwargs["json"]["messages"])
            self.assertNotIn("Example Garden Host", messages)
            self.assertNotIn(site, messages)

            bill = review_document("utility_bill", site_address=conflicting_site, document_name="Fable Operator")
            self.assertEqual(bill["observation"]["field_checks"], [{"field": "station_address", "outcome": "possible_mismatch"}])
            identity = review_document("identity_proof", document_name="Fable Operator")
            self.assertEqual(identity["observation"]["field_checks"], [{"field": "contact_name", "outcome": "uncertain"}])

            with connect() as db:
                db.execute("""
                    UPDATE nvidia_document_reviews SET prompt_version = 'document-review-ocr-v3', observation = observation - 'field_checks'
                    WHERE document_id = %s
                """, (ids["identity_proof"],))
                db.commit()
            previous = next(item for item in self.call(path, admin)["reviews"] if item["document_id"] == ids["identity_proof"])
            self.assertTrue(previous["retryable"])
            self.assertEqual(previous["observation"]["field_checks"], [])
            rerun = review_document("identity_proof", document_name="Fictional Reviewer")
            self.assertFalse(rerun["retryable"])
            self.assertEqual(rerun["observation"]["field_checks"], [{"field": "contact_name", "outcome": "possible_mismatch"}])

        events = json.dumps(self.call(f"/admin/audit/history?target_id={review['id']}", admin)["entries"])
        self.assertIn("possible_mismatch", events)
        self.assertNotIn(conflicting_site, events)
        self.assertNotIn("Fictional Reviewer", events)
        self.assertTrue(any(item["id"] == review["id"] for item in self.call("/admin/reviews", admin)))

    def check_cross_document_identifiers(self, admin):
        operator = self.call("/auth/operator/signup", payload={"display_name": "Example Idholder", "company": "Synthetic ID Host",
            "payout_destination": "demo_wallet", "operator_type": "private", "phone": "+919000001732",
            "email": "identifier-host@chargelink.test", "password": "identifier-demo-only"}, expected=201)["token"]
        identifiers = {"identity_proof": "ZZZPI1234Z", "property_permission": "YYYPY9876Y"}
        files = {kind: self.call(f"/operator/documents/{kind}", operator, pdf_sample(
                f"SYNTHETIC SAMPLE\nExample Idholder\nPAN: {value}"), expected=201)["id"]
                 for kind, value in identifiers.items()}
        station = {"name": "Synthetic identifier site", "station_type": "private", "address": "70 Sample Road, Pune 411001",
                   "public_area": "Synthetic area", "latitude": 18.65, "longitude": 74.06}
        charger = {"charger_type": "AC", "connector_type": "Type 2", "power_kw": 11, "price_per_hour_paise": 22000,
                   "schedule": [{"weekday": 1, "opens_at": "08:00", "closes_at": "20:00"}]}
        self.call("/operator/stations", operator, {"station": station, "chargers": [charger]}, expected=201)
        for _ in range(2):
            with connect() as db:
                run_verification(db)
        queue = self.call("/admin/reviews", admin)
        item = next(row for row in queue if row["name"] == station["name"])
        path = f"/admin/reviews/station/{item['id']}/document-ai"
        with patch("app.nvidia_document_review.requests.post") as post:
            for kind, value in identifiers.items():
                subject = "holder" if kind == "identity_proof" else "grantee"
                response_json = json.dumps({"detected_type": kind, "expiry_date": None, "document_name": "Example Idholder",
                                            "identifiers": [{"kind": "pan", "subject": subject, "value": value}]})
                post.return_value = Mock(status_code=200, json=lambda: {"choices": [{"finish_reason": "stop",
                                          "message": {"content": response_json}}]})
                result = self.call(path, admin, {"source": "profile", "document_id": files[kind], "synthetic_confirmed": True})
                self.assertEqual(result["observation"]["identifier_checks"], [{"kind": "pan", "outcome": "format_ok"}])
        page_result = self.call(path, admin)
        self.assertEqual(page_result["identifier_comparisons"], [{"kind": "pan", "outcome": "possible_mismatch"}])
        self.assertNotIn("identifier_fingerprints", json.dumps(page_result))
        audit = self.call(f"/admin/audit/history?target_id={item['id']}", admin)
        for value in identifiers.values():
            self.assertNotIn(value, json.dumps(page_result))
            self.assertNotIn(value, json.dumps(audit))


if __name__ == "__main__":
    unittest.main()
