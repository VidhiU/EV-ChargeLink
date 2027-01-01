import base64
import json
import os
import secrets
import socket
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from io import BytesIO
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen
from uuid import uuid4
from unittest.mock import patch
from zoneinfo import ZoneInfo

import psycopg
from PIL import Image
from psycopg import sql
from psycopg.types.json import Jsonb

from app.auth import password_hash
from app.database import connect
from app.migrate import migrate
from app.provision_admin import provision_admin
from app.seed import demo_id, seed
from app.verification import run_verification


def proof(kind, reference):
    return {"document_type": kind, "filename": f"{kind}.txt",
            "base64": base64.b64encode(f"CHARGELINK DEMO: PASS\n{reference}".encode()).decode()}


def station(name):
    digest = sha256(name.encode()).digest()
    return {"name": name, "station_type": "authorized", "address": "Sample address", "public_area": name,
            "latitude": round(18.6 + int.from_bytes(digest[:4], "big") % 100000 / 1_000_000, 6),
            "longitude": round(73.9 + int.from_bytes(digest[4:8], "big") % 100000 / 1_000_000, 6),
            "documents": [proof("setup_photo", f"{name}-setup"), proof("installation_photo", f"{name}-install")]}


def charger(reference, power, price, weekday):
    return {"charger_type": "DC", "connector_type": "CCS2", "power_kw": power, "price_per_hour_paise": price,
            "schedule": [{"weekday": weekday, "opens_at": "08:00", "closes_at": "20:00"}],
            "documents": [proof("charger_datasheet", f"{reference}-spec"), proof("charger_photo", f"{reference}-photo")]}


def photo(slot, color):
    image = Image.new("RGB", (240, 160), color)
    exif = Image.Exif()
    exif[0x010E] = "Synthetic private metadata"
    buffer = BytesIO()
    image.save(buffer, "JPEG", exif=exif)
    return {"slot": slot, "filename": f"sample-{slot}.jpg", "base64": base64.b64encode(buffer.getvalue()).decode()}


class ChargerBatchTests(unittest.TestCase):
    def call(self, path, token=None, payload=None, expected=200, method=None, binary=False, user_agent=None):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        if user_agent:
            headers["User-Agent"] = user_agent
        if payload is not None:
            headers["Content-Type"] = "application/json"
        request = Request(self.url + path, headers=headers,
                          data=json.dumps(payload).encode() if payload is not None else None, method=method)
        try:
            response = urlopen(request, timeout=10)
        except HTTPError as error:
            response = error
        with response:
            self.assertEqual(response.status, expected, f"Unexpected status for {path}")
            body = response.read()
            if binary:
                self.assertEqual(response.headers["Content-Type"], "image/jpeg" if binary is True else binary)
                self.assertEqual(response.headers["Cache-Control"], "private, no-store")
                return body
            return json.loads(body) if body else None

    def verify(self, count):
        for _ in range(count):
            with connect() as db:
                run_verification(db)

    def test_batch_submission_and_captured_verification_policy(self):
        if os.getenv("APP_ENV") != "development":
            self.skipTest("Run with the local development database server.")
        original = os.environ["DATABASE_URL"]
        database = f"chargelink_batch_test_{uuid4().hex[:12]}"
        with psycopg.connect(original, autocommit=True) as manager:
            manager.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
            try:
                parts = urlsplit(original)
                with patch.dict(os.environ, {"DATABASE_URL": urlunsplit(parts._replace(path=f"/{database}")),
                                             "OPERATOR_DOCUMENT_VERIFICATION": "fixture",
                                             "JWT_SECRET": secrets.token_hex(32)}):
                    migrate()
                    seed()
                    with socket.socket() as sock:
                        sock.bind(("127.0.0.1", 0))
                        port = sock.getsockname()[1]
                    self.url = f"http://127.0.0.1:{port}/api/v1"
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
                                self.fail("The isolated API did not start.")
                            self.check_batch_workflow()
                            self.check_gallery_workflow()
                            self.check_draft_workflow()
                            self.check_charger_draft_workflow()
                            self.check_station_revision_draft_workflow()
                            self.check_charger_revision_draft_workflow()
                            self.check_audit_history()
                            self.check_sampled_approval_audits()
                            self.check_manual_review_appeals()
                            self.check_withdrawal_review_history()
                            self.check_operator_booking_history()
                            self.check_driver_booking_history()
                            self.check_technical_verification()
                            self.check_complaint_photos_and_charger_retirement()
                            self.check_account_security()
                            self.check_input_validation()
                        finally:
                            server.terminate()
                            server.wait(timeout=15)
            finally:
                manager.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(database)))

    def check_input_validation(self):
        password = "do-not-return-this-password"
        invalid_signup = self.call("/auth/operator/signup", payload={
            "display_name": " ", "company": "", "operator_type": "unknown", "email": "invalid",
            "phone": "+919876543210", "password": password,
        }, expected=422)
        errors = invalid_signup["detail"]
        self.assertEqual({error["loc"][-1] for error in errors},
                         {"display_name", "company", "operator_type", "email", "phone"})
        self.assertTrue(all("input" not in error for error in errors))
        self.assertNotIn(password, json.dumps(invalid_signup))
        self.call("/auth/driver/signup", payload={
            "display_name": "Sample Driver", "email": "form-driver@example.test", "password": " " * 12,
        }, expected=422)

        tokens = {role: self.call("/auth/password", payload={
            "role": role, "email": f"{role}@chargelink.test", "password": f"{role}-demo-only",
        })["token"] for role in ("driver", "operator", "admin")}
        driver, operator, admin = (tokens[role] for role in ("driver", "operator", "admin"))
        driver_profile = {"display_name": "Validation Driver"}
        self.call("/driver/profile", driver, {**driver_profile, "phone": "9876543210"}, method="PATCH", expected=422)
        self.call("/driver/profile", driver, {**driver_profile, "phone": None}, method="PATCH", expected=204)
        self.call("/driver/profile", driver, {**driver_profile, "phone": "+919000001731"}, method="PATCH", expected=204)
        operator_profile = {"display_name": "Validation Operator", "company": "Validation Company",
                            "payout_destination": "demo_wallet"}
        self.call("/operator/profile", operator, {**operator_profile, "phone": "+919876543210"}, method="PATCH", expected=422)
        self.call("/operator/profile", operator, {**operator_profile, "phone": "+919000001731"}, method="PATCH", expected=409)
        self.call("/operator/profile", operator, {**operator_profile, "phone": "+919000001732"}, method="PATCH", expected=204)

        bad_station = {"station": {**station("Validation station"), "latitude": 91},
                       "chargers": [{**charger("validation", 50, 40000, 0), "power_kw": -1}]}
        invalid_listing = self.call("/operator/stations", operator, bad_station, expected=422)
        self.assertEqual({tuple(error["loc"]) for error in invalid_listing["detail"]},
                         {("body", "station", "latitude"), ("body", "chargers", 0, "power_kw")})
        self.call("/driver/stations?minimum_kw=50&maximum_kw=10", driver, expected=422)
        settings = self.call("/admin/settings", admin)
        data = {**settings, "commission_bps": 10001, "hold_minutes": 0}
        invalid_settings = self.call("/admin/settings", admin, data, method="PUT", expected=422)
        self.assertEqual({error["loc"][-1] for error in invalid_settings["detail"]}, {"commission_bps", "hold_minutes"})

    def check_batch_workflow(self):
        tokens = {role: self.call("/auth/password", payload={"role": role, "email": f"{role}@chargelink.test",
                                                           "password": f"{role}-demo-only"})["token"]
                  for role in ("operator", "driver", "admin")}
        operator, driver, admin = (tokens[role] for role in ("operator", "driver", "admin"))
        rules = self.call("/admin/verification/settings", admin)
        rules.update(auto_decisions=True, max_auto_chargers=1, required_authorized_documents=[], audit_percent=0,
                     operator_explanation_detail="summary")
        self.call("/admin/verification/settings", admin, rules, method="PUT")
        bays = [charger("bulk-a", 30, 45000, 0), charger("bulk-b", 60, 55000, 1)]
        setup = {"station": station("BatchTest"), "chargers": bays}
        self.call("/operator/stations", driver, setup, expected=403)
        for invalid in ({**setup, "charger": bays[0]}, {**setup, "chargers": []}, {**setup, "chargers": bays * 6}):
            self.call("/operator/stations", operator, invalid, expected=422)
        broken = {**bays[1], "documents": [{**bays[1]["documents"][0], "base64": "invalid!!"}]}
        self.call("/operator/stations", operator, {**setup, "chargers": [bays[0], broken]}, expected=422)
        self.assertFalse(any(row["name"] == "BatchTest" for row in self.call("/operator/stations", operator)))

        station_id = self.call("/operator/stations", operator, setup, expected=201)["id"]
        path = f"/operator/stations/{station_id}"
        discovery = "/driver/stations?place=BatchTest"
        self.assertEqual(self.call(discovery, driver), [])
        listing = next(row for row in self.call("/operator/stations", operator) if row["id"] == station_id)
        self.assertEqual(len(listing["chargers"]), 2)
        self.assertEqual({(row["price_per_hour_paise"], row["schedule"][0]["weekday"]) for row in listing["chargers"]},
                         {(45000, 0), (55000, 1)})

        rules["max_auto_chargers"] = 3
        rules["operator_explanation_detail"] = "detailed"
        self.call("/admin/verification/settings", admin, rules, method="PUT")
        legacy_rules = {key: value for key, value in rules.items() if key not in ("max_auto_chargers", "operator_explanation_detail")}
        updated_rules = self.call("/admin/verification/settings", admin, legacy_rules, method="PUT")
        self.assertEqual(updated_rules["max_auto_chargers"], 3)
        self.assertEqual(updated_rules["operator_explanation_detail"], "detailed")
        self.verify(3)
        queue = self.call("/admin/reviews", admin)
        self.assertEqual(len(queue), 3)
        for item in queue:
            self.assertEqual(item["verification_outcome"], "pass")
            self.assertTrue(any("above the automatic decision limit of 1" in finding for finding in item["findings"]))
        evidence = self.call(path + "/evidence", operator)
        self.assertTrue(all("Submission exceeds the automatic decision batch limit." in item["findings"] for item in evidence))
        self.assertTrue(all(not any("limit of 1" in finding or "Synthetic pass fixture" in finding for finding in item["findings"])
                            for item in evidence))
        station_item = next(item for item in queue if item["target"] == "station")
        first_bay = next(item for item in queue if item["target"] == "charger")
        self.call(f"/admin/reviews/station/{station_item['id']}", admin, {"action": "approve"}, expected=204)
        self.assertEqual(self.call(discovery, driver), [])
        self.call(f"/admin/reviews/charger/{first_bay['id']}", admin, {"action": "approve"}, expected=204)
        self.assertEqual(len(self.call(discovery, driver)[0]["chargers"]), 1)

        # A smaller batch gets the new policy. Existing approved chargers remain visible during review.
        added = self.call(path + "/chargers/batch", operator, {"chargers": bays}, expected=201)["ids"]
        self.assertEqual(len(set(added)), 2)
        self.assertEqual(len(self.call(discovery, driver)[0]["chargers"]), 1)
        self.verify(2)
        visible = self.call(discovery, driver)[0]["chargers"]
        self.assertEqual(len(visible), 3)
        self.assertTrue(set(added) <= {bay["id"] for bay in visible})

        newcomer = self.call("/auth/operator/signup", payload={"display_name": "Test Operator", "company": "First station",
                                                              "operator_type": "authorized", "email": "batch-new@example.test",
                                                              "password": "sample-operator-password"}, expected=201)["token"]
        self.call(path + "/chargers/batch", newcomer, {"chargers": bays}, expected=404)
        first_id = self.call("/operator/stations", newcomer, {"station": station("FirstBatch"),
                             "chargers": [charger("new-a", 25, 30000, 0), charger("new-b", 35, 40000, 2)]}, expected=201)["id"]
        # Complete and approve the station first, while its charger verifications are still queued.
        with connect() as db:
            db.execute("""
                UPDATE listing_verifications SET created_at = now() - interval '1 second'
                WHERE station_revision_id IN (SELECT id FROM station_revisions WHERE station_id = %s)
            """, (first_id,))
        self.verify(1)
        first_station = next(item for item in self.call("/admin/reviews", admin) if item["name"] == "FirstBatch")
        self.call(f"/admin/reviews/station/{first_station['id']}", admin, {"action": "approve"}, expected=204)
        self.verify(2)
        remaining = [item for item in self.call(f"/operator/stations/{first_id}/evidence", newcomer) if item["target"] == "charger"]
        self.assertEqual(len(remaining), 2)
        self.assertTrue(all(item["status"] == "submitted" and item["verification_outcome"] == "pass" for item in remaining))
        self.assertTrue(all(any("minimum prior approvals" in finding for finding in item["findings"]) for item in remaining))

    def check_gallery_workflow(self):
        sessions = {role: self.call("/auth/password", payload={"role": role, "email": f"{role}@chargelink.test",
                                                               "password": f"{role}-demo-only"})
                    for role in ("operator", "driver", "admin")}
        operator, driver, admin = (sessions[role]["token"] for role in ("operator", "driver", "admin"))
        other = self.call("/auth/operator/signup", payload={"display_name": "Other Gallery Operator", "company": "Other Gallery",
                                                           "operator_type": "authorized", "email": "other-gallery@example.test",
                                                           "password": "sample-operator-password"}, expected=201)["token"]
        unonboarded = self.call("/auth/driver/signup", payload={"display_name": "Gallery Driver", "email": "gallery-driver@example.test",
                                                                "password": "sample-driver-password"}, expected=201)["token"]
        fields = station("GalleryRegression")
        bay = charger("gallery", 30, 45000, 0)
        first, second, third = photo(1, "red"), photo(2, "green"), photo(3, "blue")
        invalid = {**first, "base64": base64.b64encode(b"not an image").decode()}
        for photos in ([invalid], [first, first]):
            self.call("/operator/stations", operator, {"station": {**fields, "photos": photos}, "chargers": [bay]}, expected=422)
        self.assertFalse(any(row["name"] == fields["name"] for row in self.call("/operator/stations", operator)))

        draft_fields = {**fields, "latitude": str(fields["latitude"]), "longitude": str(fields["longitude"])}
        draft_bay = {**bay, "key": "gallery-bay", "power_kw": str(bay["power_kw"]), "price": "450"}
        draft = self.call("/operator/station-drafts", operator,
                          {"station": {**draft_fields, "photos": [first, second]}, "chargers": [draft_bay]}, expected=201)
        draft_path = f"/operator/station-drafts/{draft['id']}"
        self.assertEqual(draft["station"]["photos"], [{"slot": 1, "filename": first["filename"]},
                                                       {"slot": 2, "filename": second["filename"]}])
        self.call(draft_path, other, expected=404)
        self.call(draft_path, operator, {"version": 1, "station": {**draft_fields, "photos": [invalid]},
                                         "chargers": [draft_bay]}, method="PUT", expected=422)
        self.assertEqual(self.call(draft_path, operator)["version"], 1)
        updated = self.call(draft_path, operator, {"version": 1, "station": {**draft_fields, "remove_photo_slots": [2],
                            "photos": [third]}, "chargers": [draft_bay]}, method="PUT")
        self.assertEqual([item["slot"] for item in updated["station"]["photos"]], [1, 3])
        station_id = self.call(draft_path + "/submit", operator,
                               {"version": 2, "station": draft_fields, "chargers": [draft_bay]}, expected=201)["id"]
        listing = lambda: next(row for row in self.call("/operator/stations", operator) if row["id"] == station_id)
        discovery = "/driver/stations?place=GalleryRegression"
        public_detail = f"/driver/stations/{station_id}"
        revision_path = f"/operator/stations/{station_id}/revisions"
        ids = [item["id"] for item in listing()["photos"]]
        self.assertEqual(len(ids), 2)
        image_path = f"/station-photos/{ids[0]}"
        self.call(image_path, expected=401)
        for token in (driver, other):
            self.call(image_path, token, expected=404)
        for token in (operator, admin):
            with Image.open(BytesIO(self.call(image_path, token, binary=True))) as image:
                self.assertEqual(image.size, (240, 160))
                self.assertEqual(image.format, "JPEG")
                self.assertFalse(image.getexif())
        self.assertEqual(self.call(discovery, driver), [])

        self.verify(2)
        queue = self.call("/admin/reviews", admin)
        item = next(row for row in queue if row["target"] == "station" and row["name"] == fields["name"])
        self.assertTrue(any("Gallery photo changes" in value for value in item["findings"]))
        self.assertEqual([photo["id"] for photo in item["photos"]], ids)
        self.assertEqual(self.call(discovery, driver), [])
        self.call(f"/admin/reviews/station/{item['id']}", admin, {"action": "approve"}, expected=204)
        self.assertEqual(self.call(public_detail, driver)["photo_ids"], ids)
        self.assertEqual(self.call(discovery, driver)[0]["photo_ids"], ids)
        approved_bytes = self.call(image_path, driver, binary=True)
        self.call(image_path, unonboarded, expected=404)
        self.call(f"/operator/stations/{station_id}/availability/paused", operator, method="POST", expected=204)
        self.call(image_path, driver, expected=404)
        self.call(image_path, operator, binary=True)
        self.call(f"/operator/stations/{station_id}/availability/active", operator, method="POST", expected=204)
        self.assertEqual(self.call(image_path, driver, binary=True), approved_bytes)

        # Unchanged photos are retained for callers that submit only listing fields.
        self.call(revision_path, operator, fields, expected=201)
        self.verify(1)
        self.assertEqual(listing()["approval_status"], "approved")
        current_ids = self.call(public_detail, driver)["photo_ids"]
        self.assertEqual(len(current_ids), 2)
        self.assertEqual(self.call(f"/station-photos/{current_ids[0]}", driver, binary=True), approved_bytes)
        self.call(image_path, driver, expected=404)
        self.call(image_path, admin, binary=True)

        # A replacement stays private while pending and after rejection.
        self.call(revision_path, operator, {**fields, "photos": [photo(1, "yellow")]}, expected=201)
        pending_id = listing()["photos"][0]["id"]
        self.call(f"/station-photos/{pending_id}", driver, expected=404)
        self.verify(1)
        item = next(row for row in self.call("/admin/reviews", admin) if row["name"] == fields["name"])
        self.call(f"/admin/reviews/station/{item['id']}", admin, {"action": "reject", "reason": "Review sample"}, expected=204)
        self.assertEqual(self.call(public_detail, driver)["photo_ids"], current_ids)
        self.call(f"/station-photos/{pending_id}", driver, expected=404)
        self.call(f"/station-photos/{pending_id}", operator, binary=True)

        self.call(revision_path, operator, {**fields, "remove_photo_slots": [1, 3]}, expected=201)
        self.verify(1)
        item = next(row for row in self.call("/admin/reviews", admin) if row["name"] == fields["name"])
        self.assertEqual(item["photos"], [])
        self.assertEqual(self.call(public_detail, driver)["photo_ids"], current_ids)
        self.call(f"/admin/reviews/station/{item['id']}", admin, {"action": "approve"}, expected=204)
        self.assertEqual(self.call(public_detail, driver)["photo_ids"], [])
        self.call(f"/station-photos/{current_ids[0]}", driver, expected=404)
        owner_id = sessions["operator"]["account"]["id"]
        details = self.call(f"/admin/accounts/{owner_id}", admin)
        history = next(row for row in details["stations"] if row["id"] == station_id)["gallery_history"]
        self.assertEqual(len(history), 4)
        self.assertEqual(history[0]["photos"], [])
        self.assertTrue(history[0]["is_published"])

    def check_draft_workflow(self):
        tokens = {role: self.call("/auth/password", payload={"role": role, "email": f"{role}@chargelink.test",
                                                           "password": f"{role}-demo-only"})["token"]
                  for role in ("operator", "driver", "admin")}
        operator, driver, admin = (tokens[role] for role in ("operator", "driver", "admin"))
        other = self.call("/auth/operator/signup", payload={"display_name": "Other Draft Operator", "company": "Other",
                                                           "operator_type": "authorized", "email": "other-draft@example.test",
                                                           "password": "sample-operator-password"}, expected=201)["token"]
        base = "/operator/station-drafts"
        name = "DraftRegression"
        drafts = {"station": {"name": name, "documents": [proof("setup_photo", "draft-setup")]},
                  "chargers": [{"key": "first", "documents": [proof("charger_datasheet", "draft-spec")]},
                               {"key": "second", "power_kw": "60"}]}
        station_count = len(self.call("/operator/stations", operator))
        queue_count = len(self.call("/admin/reviews", admin))
        draft = self.call(base, operator, drafts, expected=201)
        self.assertEqual(draft["version"], 1)
        self.assertNotIn("base64", draft["station"]["documents"][0])
        self.assertEqual(len(self.call(base, operator)), 1)
        path = f"{base}/{draft['id']}"
        for token in (driver, admin):
            self.call(base, token, expected=403)
        self.call(path, other, expected=404)
        self.call(path, other, {**drafts, "version": 1}, method="PUT", expected=404)
        self.assertEqual(len(self.call("/operator/stations", operator)), station_count)
        self.assertEqual(len(self.call("/admin/reviews", admin)), queue_count)
        self.assertEqual(self.call(f"/driver/stations?place={name}", driver), [])

        second_version = {"version": 1, "station": {"name": name, "address": "Private synthetic draft"},
                          "chargers": [{"key": "first", "power_kw": "30.25"}, {"key": "replacement", "price": "650"}]}
        saved = self.call(path, operator, second_version, method="PUT")
        self.assertEqual(saved["version"], 2)
        self.assertEqual(saved["station"]["documents"][0]["filename"], "setup_photo.txt")
        self.assertEqual(saved["chargers"][0]["documents"][0]["filename"], "charger_datasheet.txt")
        self.assertEqual(saved["chargers"][1]["key"], "replacement")
        self.call(path, operator, second_version, method="PUT", expected=409)
        incomplete = {**second_version, "version": 2}
        self.call(path + "/submit", operator, incomplete, expected=422)
        self.assertEqual(self.call(path, operator)["version"], 2)
        self.assertEqual(len(self.call("/operator/stations", operator)), station_count)

        complete = {"version": 2, "station": {"name": name, "address": "Synthetic address", "public_area": name,
                    "latitude": "18.51", "longitude": "73.81", "documents": [proof("installation_photo", "draft-install")]},
                    "chargers": [{"key": "first", "power_kw": "30.25", "price": "450.50", "schedule": [
                        {"weekday": 0, "opens_at": "08:00", "closes_at": "20:00"}]},
                        {"key": "replacement", "power_kw": "60", "price": "650", "schedule": [
                            {"weekday": 2, "opens_at": "09:00", "closes_at": "18:00"}]}]}
        result = self.call(path + "/submit", operator, complete, expected=201)
        self.assertEqual(self.call(path + "/submit", operator, complete, expected=201), result)
        self.assertEqual(self.call(base, operator), [])
        self.call(path, operator, expected=404)
        listings = self.call("/operator/stations", operator)
        self.assertEqual(len(listings), station_count + 1)
        submitted = next(row for row in listings if row["id"] == result["id"])
        self.assertEqual({row["price_per_hour_paise"] for row in submitted["chargers"]}, {45050, 65000})
        evidence = self.call(f"/operator/stations/{result['id']}/evidence", operator)
        self.assertEqual({doc["document_type"] for item in evidence for doc in item["documents"]},
                         {"setup_photo", "installation_photo", "charger_datasheet"})
        discard = self.call(base, operator, drafts, expected=201)
        self.call(f"{base}/{discard['id']}?version=1", other, expected=404, method="DELETE")
        self.call(f"{base}/{discard['id']}?version=1", operator, expected=204, method="DELETE")
        self.call(f"{base}/{discard['id']}", operator, expected=404)
        self.assertEqual(self.call(base, operator), [])


    def check_charger_draft_workflow(self):
        tokens = {role: self.call("/auth/password", payload={"role": role, "email": f"{role}@chargelink.test",
                                                           "password": f"{role}-demo-only"})["token"]
                  for role in ("operator", "driver", "admin")}
        operator, driver, admin = (tokens[role] for role in ("operator", "driver", "admin"))
        other = self.call("/auth/operator/signup", payload={"display_name": "Other Charger Draft Operator", "company": "Other",
                                                           "operator_type": "authorized", "email": "other-charger-draft@example.test",
                                                           "password": "sample-operator-password"}, expected=201)["token"]
        station_id = str(demo_id("station"))
        base = f"/operator/stations/{station_id}/charger-drafts"
        public_path = f"/driver/stations/{station_id}"
        visible = self.call(public_path, driver)["chargers"]
        evidence_path = f"/operator/stations/{station_id}/evidence"
        original_evidence = self.call(evidence_path, operator)
        unfinished = {"chargers": [
            {"key": "first", "documents": [proof("charger_datasheet", "addition-draft-spec")]},
            {"key": "second", "power_kw": "60"},
        ]}
        draft = self.call(base, operator, unfinished, expected=201)
        path = f"{base}/{draft['id']}"
        self.assertEqual((draft["version"], draft["charger_count"]), (1, 2))
        self.assertNotIn("base64", draft["chargers"][0]["documents"][0])
        self.assertEqual([row["id"] for row in self.call(base, operator)], [draft["id"]])
        for token in (driver, admin):
            self.call(base, token, expected=403)
        self.call(base, other, expected=404)
        self.call(path, other, expected=404)
        self.call(path, other, {**unfinished, "version": 1}, expected=404, method="PUT")
        wrong_station = next(row["id"] for row in self.call("/operator/stations", operator) if row["id"] != station_id)
        self.call(f"/operator/stations/{wrong_station}/charger-drafts/{draft['id']}", operator, expected=404)

        partial = {"version": 1, "chargers": [{"key": "first", "power_kw": "30"}, {"key": "second", "price": "650"}]}
        updated = self.call(path, operator, partial, method="PUT")
        self.assertEqual(updated["version"], 2)
        self.assertEqual(updated["chargers"][0]["documents"][0]["filename"], "charger_datasheet.txt")
        self.call(path, operator, partial, expected=409, method="PUT")
        self.call(path + "?version=1", operator, expected=409, method="DELETE")
        self.call(path + "/submit", operator, {**partial, "version": 2}, expected=422)
        self.assertEqual(self.call(path, operator)["version"], 2)
        self.assertEqual(self.call(evidence_path, operator), original_evidence)
        self.assertEqual(self.call(public_path, driver)["chargers"], visible)

        schedule = [{"weekday": 0, "opens_at": "08:00", "closes_at": "20:00"}]
        complete = {"version": 2, "chargers": [
            {"key": "first", "power_kw": "30", "price": "450.50", "schedule": schedule},
            {"key": "second", "power_kw": "60", "price": "650", "schedule": schedule},
        ]}
        self.call(path + "/submit", other, complete, expected=404)
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: self.call(path + "/submit", operator, complete, expected=201), range(2)))
        self.assertEqual(results[0], results[1])
        self.assertEqual(len(set(results[0]["ids"])), 2)
        self.call(path, operator, expected=404)
        self.assertEqual(self.call(public_path, driver)["chargers"], visible)
        evidence = self.call(evidence_path, operator)
        self.assertEqual(len(evidence), len(original_evidence) + 2)
        self.assertTrue(any(doc["document_type"] == "charger_datasheet" for item in evidence for doc in item["documents"]))

        discarded = self.call(base, operator, unfinished, expected=201)
        discarded_path = f"{base}/{discarded['id']}"
        self.call(discarded_path + "?version=1", other, expected=404, method="DELETE")
        self.call(discarded_path + "?version=1", operator, expected=204, method="DELETE")
        self.call(discarded_path + "/submit", operator, complete, expected=404)
        self.assertEqual(self.call(base, operator), [])

    def check_station_revision_draft_workflow(self):
        tokens = {role: self.call("/auth/password", payload={"role": role, "email": f"{role}@chargelink.test",
                                                           "password": f"{role}-demo-only"})["token"]
                  for role in ("operator", "driver", "admin")}
        operator, driver, admin = (tokens[role] for role in ("operator", "driver", "admin"))
        other = self.call("/auth/operator/signup", payload={"display_name": "Other Station Editor", "company": "Other",
                                                           "operator_type": "authorized", "email": "other-station-editor@example.test",
                                                           "password": "sample-operator-password"}, expected=201)["token"]
        station_id = str(demo_id("station"))
        station_path = f"/operator/stations/{station_id}"
        public_path = f"/driver/stations/{station_id}"
        base = station_path + "/revision-drafts"

        def verify_pending():
            with connect() as db:
                pending = db.execute("SELECT count(*) AS count FROM listing_verifications WHERE outcome = 'pending'").fetchone()["count"]
            self.verify(pending)

        baseline = {**station("StationRevisionDraftRegression"), "photos": [photo(1, "red"), photo(2, "green")]}
        self.call(station_path + "/revisions", operator, baseline, expected=201)
        verify_pending()
        approved = next(item for item in self.call("/admin/reviews", admin) if item["name"] == baseline["name"])
        self.call(f"/admin/reviews/station/{approved['id']}", admin, {"action": "approve"}, expected=204)
        public_photos = self.call(public_path, driver)["photo_ids"]
        self.assertEqual(len(public_photos), 2)
        listing = next(item for item in self.call("/operator/stations", operator) if item["id"] == station_id)
        self.assertEqual(listing["revision_id"], approved["id"])

        name = "UpdatedStationDraftRegression"
        fields = {"name": name, "address": "Synthetic address", "public_area": name, "latitude": "18.51", "longitude": "73.81"}
        data = {"base_revision_id": listing["revision_id"], "station": {**fields, "remove_photo_slots": [1],
                "photos": [photo(2, "blue")], "documents": [proof("setup_photo", "revised-station-draft")]}}
        draft = self.call(base, operator, data, expected=201)
        path = f"{base}/{draft['id']}"
        stale = self.call(base, operator, {**data, "station": fields}, expected=201)
        stale_path = f"{base}/{stale['id']}"
        self.assertEqual([row["id"] for row in draft["base_photos"]], public_photos)
        self.assertEqual(draft["remove_photo_slots"], [1])
        self.assertEqual(draft["station"]["photos"], [{"slot": 2, "filename": "sample-2.jpg"}])
        self.assertEqual(draft["station"]["documents"], [{"document_type": "setup_photo", "filename": "setup_photo.txt"}])
        for token in (driver, admin):
            self.call(base, token, expected=403)
        self.call(path, other, expected=404)
        self.call(path, other, {**data, "version": 1}, expected=404, method="PUT")

        update = {"version": 1, "base_revision_id": listing["revision_id"], "station": fields}
        saved = self.call(path, operator, update, method="PUT")
        self.assertEqual(saved["version"], 2)
        self.assertEqual(saved["remove_photo_slots"], [1])
        self.assertEqual(saved["station"]["photos"], draft["station"]["photos"])
        self.call(path, operator, update, expected=409, method="PUT")
        self.assertEqual(self.call(public_path, driver)["photo_ids"], public_photos)
        self.assertFalse(any(item["name"] == name for item in self.call("/admin/reviews", admin)))

        submission = {**update, "version": 2}
        self.call(path + "/submit", other, submission, expected=404)
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: self.call(path + "/submit", operator, submission, expected=201), range(2)))
        self.assertEqual(results[0], results[1])
        revision_id = results[0]["id"]
        self.call(path, operator, expected=404)
        evidence = next(row for row in self.call(station_path + "/evidence", operator) if row["id"] == revision_id)
        self.assertEqual([row["document_type"] for row in evidence["documents"]], ["setup_photo"])
        self.assertEqual([row["slot"] for row in evidence["photos"]], [2])
        self.assertEqual(self.call(public_path, driver)["photo_ids"], public_photos)
        self.call(f"/station-photos/{evidence['photos'][0]['id']}", driver, expected=404)
        self.call(stale_path + "/submit", operator, update, expected=409)
        self.assertEqual(self.call(stale_path, operator)["base_revision_id"], approved["id"])
        self.call(stale_path + "?version=1", operator, expected=204, method="DELETE")
        self.assertEqual(self.call(base, operator), [])

        verify_pending()
        self.call(f"/admin/reviews/station/{revision_id}", admin, {"action": "approve"}, expected=204)
        self.assertEqual(self.call(public_path, driver)["photo_ids"], [evidence["photos"][0]["id"]])

    def check_charger_revision_draft_workflow(self):
        tokens = {role: self.call("/auth/password", payload={"role": role, "email": f"{role}@chargelink.test",
                                                           "password": f"{role}-demo-only"})["token"]
                  for role in ("operator", "driver", "admin")}
        operator, driver, admin = (tokens[role] for role in ("operator", "driver", "admin"))
        other = self.call("/auth/operator/signup", payload={"display_name": "Other Charger Editor", "company": "Other",
                                                           "operator_type": "authorized", "email": "other-charger-editor@example.test",
                                                           "password": "sample-operator-password"}, expected=201)["token"]
        rules = self.call("/admin/verification/settings", admin)
        self.call("/admin/verification/settings", admin, {**rules, "auto_decisions": False}, method="PUT")
        station_id, charger_id = str(demo_id("station")), str(demo_id("charger"))
        station_path = f"/operator/stations/{station_id}"
        charger_path = f"{station_path}/chargers/{charger_id}"
        base = charger_path + "/revision-drafts"
        listing_path = station_path + "/charger-revision-drafts"
        public_path = f"/driver/stations/{station_id}"
        day = datetime.now(ZoneInfo("Asia/Kolkata")).date() + timedelta(days=1)
        slots_path = f"/driver/chargers/{charger_id}/slots?day={day}"

        def public_charger():
            return next(item for item in self.call(public_path, driver)["chargers"] if item["id"] == charger_id)

        public_before = public_charger()
        slots_before = self.call(slots_path, driver)
        station = next(item for item in self.call("/operator/stations", operator) if item["id"] == station_id)
        current = next(item for item in station["chargers"] if item["id"] == charger_id)
        other_charger = next(item for item in station["chargers"] if item["id"] != charger_id)
        base_revision = current["revision_id"]
        queue_before = self.call("/admin/reviews", admin)
        evidence_before = self.call(station_path + "/evidence", operator)

        unfinished = {"base_revision_id": base_revision, "charger": {"power_kw": "42.5", "documents": [
            proof("charger_datasheet", "charger-revision-datasheet"), proof("charger_photo", "charger-revision-photo"),
        ]}}
        draft = self.call(base, operator, unfinished, expected=201)
        path = f"{base}/{draft['id']}"
        self.assertEqual(draft["charger_id"], charger_id)
        self.assertEqual(draft["version"], 1)
        self.assertNotIn("base64", draft["charger"]["documents"][0])
        self.assertEqual([item["id"] for item in self.call(listing_path, operator)], [draft["id"]])
        for token in (driver, admin):
            self.call(listing_path, token, expected=403)
        self.call(listing_path, other, expected=404)
        self.call(path, other, expected=404)
        self.call(f"{station_path}/chargers/{other_charger['id']}/revision-drafts/{draft['id']}", operator, expected=404)
        self.call(f"{station_path}/chargers/{other_charger['id']}/revision-drafts", operator, unfinished, expected=409)
        self.call(path + "/submit", operator, {**unfinished, "version": 1}, expected=422)

        schedule = [{"weekday": day.weekday(), "opens_at": "10:00", "closes_at": "12:00"}]
        fields = {"power_kw": "42.5", "price": "675.25", "schedule": schedule}
        update = {"base_revision_id": base_revision, "version": 1,
                  "charger": {**fields, "remove_documents": ["charger_photo"]}}
        saved = self.call(path, operator, update, method="PUT")
        self.assertEqual(saved["version"], 2)
        self.assertEqual(saved["charger"]["schedule"], schedule)
        self.assertEqual(saved["charger"]["documents"], [{"document_type": "charger_datasheet", "filename": "charger_datasheet.txt"}])
        self.call(path, operator, update, method="PUT", expected=409)
        self.call(path + "?version=1", operator, method="DELETE", expected=409)
        self.assertEqual(self.call("/admin/reviews", admin), queue_before)
        self.assertEqual(self.call(station_path + "/evidence", operator), evidence_before)
        self.assertEqual(public_charger(), public_before)
        self.assertEqual(self.call(slots_path, driver), slots_before)

        stale = self.call(base, operator, {"base_revision_id": base_revision, "charger": fields}, expected=201)
        stale_path = f"{base}/{stale['id']}"
        submission = {**update, "version": 2, "charger": fields}
        self.call(path + "/submit", other, submission, expected=404)
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: self.call(path + "/submit", operator, submission, expected=201), range(2)))
        self.assertEqual(results[0], results[1])
        revision = results[0]["id"]
        self.call(path, operator, expected=404)
        self.assertEqual(public_charger(), public_before)
        self.assertEqual(self.call(slots_path, driver), slots_before)
        self.call(stale_path + "/submit", operator, update, expected=409)
        self.call(stale_path + "?version=1", other, method="DELETE", expected=404)
        self.call(stale_path + "?version=1", operator, method="DELETE", expected=204)
        self.assertEqual(self.call(listing_path, operator), [])

        self.verify(1)
        entry = next(item for item in self.call("/admin/reviews", admin) if item["id"] == revision)
        self.assertEqual([doc["document_type"] for doc in entry["documents"]], ["charger_datasheet"])
        self.call(f"/admin/reviews/charger/{revision}", admin, {"action": "approve"}, expected=204)
        self.assertEqual(public_charger()["price_per_hour_paise"], 67525)
        self.assertEqual([slot["starts_at"][11:16] for slot in self.call(slots_path, driver)], ["10:00", "11:00"])
        direct = self.call(charger_path + "/revisions", operator, charger("direct-charger-edit", 30, 45000, 0), expected=201)
        self.assertEqual(direct["id"], charger_id)
        self.assertEqual(public_charger()["price_per_hour_paise"], 67525)

    def check_audit_history(self):
        tokens = {role: self.call("/auth/password", payload={"role": role, "email": f"{role}@chargelink.test",
                                                           "password": f"{role}-demo-only"})["token"]
                  for role in ("operator", "driver", "admin")}
        admin = tokens["admin"]
        path = "/admin/audit/history"
        self.call(path, expected=401)
        for role in ("driver", "operator"):
            self.call(path, tokens[role], expected=403)

        def history(**filters):
            return self.call(path + "?" + urlencode(filters), admin)

        approvals = history(source="ai", q="listing approved")["entries"]
        self.assertTrue(approvals)
        approved = approvals[0]
        events = history(source="ai", target_id=approved["target_id"])["entries"]
        completed = next(row for row in events if row["action"] == "verification_finished")
        self.assertEqual(completed["reason"], approved["reason"])
        self.assertEqual(completed["data"]["outcome"], "pass")
        self.assertEqual(completed["data"]["confidence"], 99)
        self.assertEqual(completed["data"]["risk"], "low")
        for field in ("model", "findings", "checks"):
            self.assertTrue(completed["data"][field])

        marker = f"Audit fixture {uuid4().hex}"
        target, other_target = uuid4(), uuid4()
        boundary = datetime(2025, 7, 2, 18, 29, 58, tzinfo=UTC)
        ids = [uuid4() for _ in range(205)]
        next_day, during_paging = uuid4(), uuid4()
        insert_event = """
            INSERT INTO audit_log (id, actor_id, actor_type, action, target_id, reason, created_at)
            VALUES (%s, %s, 'user', 'audit_history_fixture', %s, %s, %s)
        """
        with connect() as db, db.cursor() as cursor:
            cursor.executemany(insert_event, [(event, demo_id("admin"), target, marker, boundary) for event in ids])
            cursor.execute(insert_event, (next_day, demo_id("admin"), target, marker, boundary + timedelta(seconds=2)))
            cursor.execute(insert_event, (uuid4(), demo_id("driver"), target, marker, boundary))
            cursor.execute(insert_event, (uuid4(), demo_id("admin"), other_target, marker, boundary))

        filters = {"source": "admin", "q": marker.upper(), "target_id": str(target),
                   "from_date": "2025-07-02", "to_date": "2025-07-02"}
        page = history(**filters)
        self.assertEqual(len(page["entries"]), 25)
        self.assertEqual(page["entries"][0]["actor_name"], "ChargeLink Admin")
        with connect() as db:
            db.execute(insert_event, (during_paging, demo_id("admin"), target, marker, boundary + timedelta(seconds=1)))

        seen = []
        for _ in range(10):
            seen.extend(row["id"] for row in page["entries"])
            if page["older_cursor"] is None:
                break
            page = history(**filters, cursor=page["older_cursor"])
        self.assertEqual(seen, [str(event) for event in sorted(ids, reverse=True)])
        self.assertEqual(history(**filters)["entries"][0]["id"], str(during_paging))
        july_three = {**filters, "from_date": "2025-07-03", "to_date": "2025-07-03"}
        self.assertEqual([row["id"] for row in history(**july_three)["entries"]], [str(next_day)])
        self.assertEqual(history(q=str(during_paging))["entries"][0]["id"], str(during_paging))
        self.assertEqual(len(history(source="driver", q=marker, target_id=target)["entries"]), 1)
        self.assertEqual(len(self.call("/admin/audit", admin)), 200)
        self.call(path + "?from_date=2025-07-03&to_date=2025-07-02", admin, expected=422)
        self.call(path + "?cursor=invalid", admin, expected=422)

    def check_sampled_approval_audits(self):
        tokens = {role: self.call("/auth/password", payload={"role": role, "email": f"{role}@chargelink.test",
                                                           "password": f"{role}-demo-only"})["token"]
                  for role in ("operator", "driver", "admin")}
        operator, driver, admin = (tokens[role] for role in ("operator", "driver", "admin"))
        path = "/admin/verification/samples"
        self.call(path, expected=401)
        self.call(path, operator, expected=403)
        self.call(path, driver, expected=403)
        self.call(path + "?cursor=invalid", admin, expected=422)
        rules = self.call("/admin/verification/settings", admin)
        self.call("/admin/verification/settings", admin, {**rules, "auto_decisions": True, "audit_percent": 100,
                                                           "required_authorized_documents": []}, method="PUT")
        station_id = str(demo_id("station"))
        station_path = f"/operator/stations/{station_id}"
        day = datetime.now(ZoneInfo("Asia/Kolkata")).date() + timedelta(days=1)
        bays = [charger("audit-sample-review", 30, 34000, day.weekday()),
                charger("audit-sample-revoke", 30, 36000, day.weekday())]
        first_id, second_id = self.call(station_path + "/chargers/batch", operator, {"chargers": bays}, expected=201)["ids"]
        with connect() as db:
            pending = db.execute("SELECT count(*) AS count FROM listing_verifications WHERE outcome = 'pending'").fetchone()["count"]
        self.verify(pending)

        listing = next(row for row in self.call("/operator/stations", operator) if row["id"] == station_id)
        revisions = {row["id"]: row["revision_id"] for row in listing["chargers"]}
        samples = self.call(path, admin)["samples"]
        by_revision = {sample["revision_id"]: sample for sample in samples}
        first = by_revision[revisions[first_id]]
        second = by_revision[revisions[second_id]]
        first_path = f"{path}/{first['id']}"
        second_path = f"{path}/{second['id']}"
        notifications = self.call("/notifications", admin)
        self.assertTrue(any(row["link"] == first_path for row in notifications))
        detail = self.call(first_path, admin)
        self.assertTrue(detail["can_revoke"])
        self.assertEqual(detail["confidence"], 99)
        self.assertEqual({doc["document_type"] for doc in detail["documents"]}, {"charger_datasheet", "charger_photo"})
        self.assertEqual({check["outcome"] for check in detail["checks"]}, {"pass"})
        self.call(first_path, operator, expected=403)
        review = {"action": "reviewed", "reason": "Checked the captured synthetic evidence."}
        self.call(first_path + "/review", operator, review, expected=403)
        self.call(first_path + "/review", admin, {**review, "reason": " "}, expected=422)
        self.call(first_path + "/review", admin, review, expected=204)
        self.call(first_path + "/review", admin, review, expected=409)
        reviewed = self.call(first_path, admin)
        self.assertEqual(reviewed["audit_outcome"], "reviewed")
        self.assertEqual(reviewed["reviewer_name"], "ChargeLink Admin")
        self.assertEqual(reviewed["audit_reason"], review["reason"])
        self.assertTrue(reviewed["reviewed_at"])

        slots = self.call(f"/driver/chargers/{second_id}/slots?day={day}", driver)
        booking = self.call("/driver/bookings", driver, {"charger_id": second_id, "vehicle_id": str(demo_id("vehicle")),
                             "starts_at": slots[0]["starts_at"], "request_id": str(uuid4())}, expected=201)
        payment_path = f"/driver/bookings/{booking['id']}/test-payment"
        self.assertEqual(self.call(payment_path, driver, {"result": "success", "request_id": str(uuid4())})["booking"]["status"], "confirmed")
        revoke = {"action": "revoked", "reason": "Sample audit identified a problem with the synthetic evidence."}
        self.call(second_path + "/review", admin, revoke, expected=204)
        self.call(second_path + "/review", admin, revoke, expected=409)
        revoked = self.call(second_path, admin)
        self.assertEqual(revoked["audit_outcome"], "revoked")
        self.assertFalse(revoked["can_revoke"])
        booking = self.call(f"/driver/bookings/{booking['id']}", driver)
        self.assertEqual((booking["status"], booking["payment_status"], booking["refund_paise"]), ("cancelled", "refunded", 36000))
        published = self.call(f"/driver/stations/{station_id}", driver)["chargers"]
        self.assertIn(first_id, {row["id"] for row in published})
        self.assertNotIn(second_id, {row["id"] for row in published})
        done = {row["id"]: row["audit_outcome"] for row in self.call(path + "?status=completed", admin)["samples"]}
        self.assertEqual({done[first["id"]], done[second["id"]]}, {"reviewed", "revoked"})
        self.assertTrue({first["id"], second["id"]}.isdisjoint(row["id"] for row in self.call(path, admin)["samples"]))
        events = self.call("/admin/audit/history?" + urlencode({"target_id": revisions[second_id], "source": "admin"}), admin)["entries"]
        self.assertCountEqual([event["action"] for event in events], ["listing_approval_revoked", "verification_sample_reviewed"])

    def check_manual_review_appeals(self):
        tokens = {role: self.call("/auth/password", payload={"role": role, "email": f"{role}@chargelink.test",
                                                           "password": f"{role}-demo-only"})["token"]
                  for role in ("operator", "driver", "admin")}
        operator, driver, admin = (tokens[role] for role in ("operator", "driver", "admin"))
        queue = "/admin/appeals/queue"
        self.call(queue, expected=401)
        self.call(queue, driver, expected=403)
        self.call(queue, operator, expected=403)
        self.call(queue + "?cursor=invalid", admin, expected=422)
        rules = self.call("/admin/verification/settings", admin)
        self.call("/admin/verification/settings", admin, {**rules, "auto_decisions": False}, method="PUT")
        profile_document = "/operator/documents/business_registration"
        previous = self.call(profile_document, operator, proof("business_registration", "appeal-profile-original"), expected=201)
        station_id = str(demo_id("station"))
        revision_path = f"/operator/stations/{station_id}/revisions"
        public_path = f"/driver/stations/{station_id}"
        public_before = self.call(public_path, driver)
        name = "AppealReviewFixture"
        submission = {**station(name), "photos": [photo(1, "orange")]}
        self.call(revision_path, operator, submission, expected=201)
        replacement = self.call(profile_document, operator, proof("business_registration", "appeal-profile-replacement"), expected=201)
        self.verify(1)
        original = next(row for row in self.call("/admin/reviews", admin) if row["target"] == "station" and row["name"] == name)
        reason = "The sample needs a manual second look."
        self.call(f"/admin/reviews/station/{original['id']}", admin, {"action": "reject", "reason": reason}, expected=204)
        record = next(row for row in self.call("/operator/appeals", operator) if row["station_revision_id"] == original["id"])
        request_path = f"/operator/appeals/{record['id']}"
        count_before = self.call("/admin/overview", admin)["awaiting_review"]
        request = {"reason": "Please review the station and gallery samples again."}
        appeal_id = self.call(request_path, operator, request, expected=201)["id"]
        self.call(request_path, operator, request, expected=409)
        self.call(revision_path, operator, {**submission, "name": "NewerAppealFixture"}, expected=409)
        self.assertEqual(self.call("/admin/overview", admin)["awaiting_review"], count_before + 1)
        self.assertIn(f"/admin/reviews/appeals/{appeal_id}", {row["link"] for row in self.call("/notifications", admin)})
        self.assertEqual([row["id"] for row in self.call(queue + "?" + urlencode({"q": name.lower()}), admin)["entries"]], [appeal_id])
        self.assertEqual(self.call(queue + "?q=no-matching-appeal", admin)["entries"], [])

        path = f"/admin/appeals/{appeal_id}"
        self.call(path, operator, expected=403)
        self.call(path, driver, expected=403)
        detail = self.call(path, admin)
        self.assertEqual((detail["revision_id"], detail["status"]), (original["id"], "requested"))
        self.assertEqual(detail["rejection_reason"], reason)
        self.assertEqual(detail["rejector_name"], "ChargeLink Admin")
        self.assertEqual(detail["appeal_reason"], request["reason"])
        self.assertEqual(detail["documents"], original["documents"])
        self.assertEqual(detail["photos"], original["photos"])
        self.assertEqual([row["id"] for row in detail["operator_documents"]], [previous["id"]])
        self.assertNotIn(replacement["id"], {row["document_id"] for row in detail["checks"]})
        self.assertEqual(self.call(public_path, driver)["published_revision_id"], public_before["published_revision_id"])

        decision = {"decision": "approved", "reason": ("Recorded review of submitted evidence. " * 15).strip()}
        self.assertTrue(500 < len(decision["reason"]) <= 600)
        self.call(path, operator, decision, expected=403)
        self.call(path, admin, decision, expected=204)
        self.call(path, admin, decision, expected=409)
        decided = self.call(path, admin)
        self.assertEqual((decided["status"], decided["reviewer_name"], decided["decision_reason"]),
                         ("approved", "ChargeLink Admin", decision["reason"]))
        self.assertTrue(decided["decided_at"])
        self.assertNotIn(appeal_id, {row["id"] for row in self.call(queue, admin)["entries"]})
        self.assertEqual(self.call("/admin/overview", admin)["awaiting_review"], count_before)
        public_after = self.call(public_path, driver)
        self.assertEqual(public_after["published_revision_id"], original["id"])
        self.assertEqual(public_after["photo_ids"], [row["id"] for row in original["photos"]])
        events = self.call("/admin/audit/history?" + urlencode({"target_id": appeal_id}), admin)["entries"]
        self.assertCountEqual([entry["action"] for entry in events], ["listing_appeal_requested", "listing_appeal_approved"])

    def check_withdrawal_review_history(self):
        tokens = {role: self.call("/auth/password", payload={"role": role, "email": f"{role}@chargelink.test",
                                                           "password": f"{role}-demo-only"})["token"]
                  for role in ("operator", "driver", "admin")}
        operator, driver, admin = (tokens[role] for role in ("operator", "driver", "admin"))
        other = self.call("/auth/operator/signup", payload={"display_name": "Other Payout Operator", "company": "Other Payouts",
                                                          "operator_type": "authorized", "email": "other-payout@example.test",
                                                          "password": "sample-operator-password"}, expected=201)
        owner = demo_id("operator")
        own_history = "/operator/withdrawals/history"
        admin_history = "/admin/withdrawals/history"
        self.call(own_history, expected=401)
        self.call(own_history, driver, expected=403)
        self.call(admin_history, operator, expected=403)
        self.call(admin_history + "?cursor=invalid", admin, expected=422)
        old_time = datetime(2025, 7, 4, 7, tzinfo=UTC)
        past, other_id = [uuid4() for _ in range(104)], uuid4()
        slot = uuid4()
        with connect() as db, db.cursor() as cursor:
            cursor.execute("INSERT INTO booking_slots (id, charger_id, starts_at) VALUES (%s, %s, %s)",
                           (slot, demo_id("charger"), old_time))
            cursor.execute("""
                INSERT INTO bookings (id, slot_id, driver_id, vehicle_id, request_id, status, amount_paise, commission_paise,
                    hold_expires_at, confirmed_at, release_eligible_at, settled_at, snapshot)
                VALUES (%s, %s, %s, %s, %s, 'completed', 300000, 30000, %s, %s, %s, %s, '{"station_name":"Payout fixture"}')
            """, (uuid4(), slot, demo_id("driver"), demo_id("vehicle"), uuid4(), old_time, old_time, old_time, old_time))
            cursor.executemany("""
                INSERT INTO withdrawals (id, operator_id, amount_paise, balance_at_request_paise, status,
                    reason, decided_by, decided_at, created_at, payout_reference)
                VALUES (%s, %s, 10000, 100000, %s, 'Synthetic earlier request', %s, %s, %s, %s)
            """, [(item, owner, "paid" if item == past[0] else "rejected", demo_id("admin"), old_time, old_time,
                   f"DEMO-{item}" if item == past[0] else None) for item in past] +
                  [(other_id, other["account"]["id"], "rejected", demo_id("admin"), old_time, old_time, None)])

        rejected = self.call(own_history + "?status=rejected", operator)
        seen = []
        for _ in range(5):
            seen.extend(row["id"] for row in rejected["withdrawals"])
            if rejected["older_cursor"] is None:
                break
            rejected = self.call(own_history + "?" + urlencode({"status": "rejected", "cursor": rejected["older_cursor"]}), operator)
        self.assertEqual(seen, [str(item) for item in sorted(past[1:], reverse=True)])
        other_rows = self.call(own_history, other["token"])["withdrawals"]
        self.assertEqual([row["id"] for row in other_rows], [str(other_id)])
        self.assertEqual(len(self.call("/operator/wallet", operator)["withdrawals"]), 100)
        self.assertEqual(len(self.call("/operator/wallet?withdrawal_limit=5", operator)["withdrawals"]), 5)

        wallet = self.call("/operator/wallet?withdrawal_limit=0", operator)
        balance = wallet["redeemable_paise"]
        profile = self.call("/operator/profile", operator)
        self.call("/operator/profile", operator, {**profile, "payout_destination": "demo_bank"}, method="PATCH", expected=204)
        first = self.call("/operator/withdrawals", operator, {"amount_paise": 60000}, expected=201)["id"]
        self.call("/operator/profile", operator, {**profile, "payout_destination": "demo_wallet"}, method="PATCH", expected=204)
        second = self.call("/operator/withdrawals", operator, {"amount_paise": 40000}, expected=201)["id"]
        first_path = f"/admin/withdrawals/{first}"
        second_path = f"/admin/withdrawals/{second}"
        self.assertIn(first_path, {item["link"] for item in self.call("/notifications", admin)})
        self.call(first_path, operator, expected=403)
        self.call(first_path, driver, expected=403)
        first_review = self.call(first_path, admin)
        first_row = first_review["withdrawal"]
        self.assertEqual((first_row["balance_at_request_paise"], first_row["payout_destination"]), (balance, "demo_bank"))
        self.assertEqual(self.call(second_path, admin)["withdrawal"]["payout_destination"], "demo_wallet")
        self.assertEqual([row["id"] for row in first_review["earlier_requests"]],
                         [str(item) for item in sorted(past, reverse=True)[:10]])
        earlier = self.call(first_path + "?" + urlencode({"cursor": first_review["older_cursor"]}), admin)["earlier_requests"]
        self.assertEqual([row["id"] for row in earlier], [str(item) for item in sorted(past, reverse=True)[10:20]])
        forged = json.dumps({"created_at": "2099-01-01T00:00:00Z", "id": second})
        bounded = self.call(first_path + "?" + urlencode({"cursor": forged}), admin)
        self.assertEqual(bounded["earlier_requests"], first_review["earlier_requests"])
        pending = self.call(admin_history + "?" + urlencode({"status": "requested", "q": profile["company"]}), admin)["withdrawals"]
        self.assertEqual({item["id"] for item in pending}, {first, second})

        self.call(second_path, admin, {"action": "rejected", "reason": "Test payout rejected."}, expected=204)
        self.call(first_path, admin, {"action": "paid", "reason": "Test payout processed."}, expected=204)
        self.call(first_path, admin, {"action": "paid", "reason": "Duplicate payout attempt."}, expected=409)
        reviewed = self.call(first_path, admin)
        self.assertEqual(reviewed["reviewer_name"], "ChargeLink Admin")
        self.assertEqual(reviewed["withdrawal"]["payout_reference"], f"DEMO-{first}")
        payouts = self.call(admin_history + "?" + urlencode({"status": "paid", "q": f"demo-{first}"}), admin)
        self.assertEqual([item["id"] for item in payouts["withdrawals"]], [first])
        self.assertEqual(self.call("/operator/wallet?withdrawal_limit=0", operator)["redeemable_paise"], balance - 60000)
        self.assertIn("/operator/withdrawals", {item["link"] for item in self.call("/notifications", operator)})

    def check_operator_booking_history(self):
        tokens = {role: self.call("/auth/password", payload={"role": role, "email": f"{role}@chargelink.test",
                                                           "password": f"{role}-demo-only"})["token"]
                  for role in ("operator", "driver", "admin")}
        operator = tokens["operator"]
        other = self.call("/auth/operator/signup", payload={"display_name": "Other Session Operator", "company": "Other Sessions",
                                                          "operator_type": "authorized", "email": "other-sessions@example.test",
                                                          "password": "sample-operator-password"}, expected=201)
        path = "/operator/bookings/history"
        self.call(path, expected=401)
        for role in ("driver", "admin"):
            self.call(path, tokens[role], expected=403)
        self.call(path + "?past_cursor=invalid", operator, expected=422)
        self.call(path + "?from_date=2025-07-03&to_date=2025-07-02", operator, expected=422)

        station_id, other_station = uuid4(), uuid4()
        first_bay, second_bay, other_bay = uuid4(), uuid4(), uuid4()
        past_start = datetime(2025, 7, 2, 18, 29, tzinfo=UTC)
        ongoing = datetime.now(UTC) - timedelta(minutes=30)
        snapshot = Jsonb({"station_name": "Session history fixture", "address": "Synthetic location", "station_type": "authorized",
                          "charger_type": "DC", "connector_type": "CCS2", "power_kw": 30, "vehicle": "Synthetic EV",
                          "vehicle_registration": "TEST", "latitude": 18.5, "longitude": 73.8})
        with connect() as db:
            db.execute("INSERT INTO stations (id, operator_id) VALUES (%s, %s), (%s, %s)",
                       (station_id, demo_id("operator"), other_station, other["account"]["id"]))
            db.execute("INSERT INTO chargers (id, station_id) VALUES (%s, %s), (%s, %s), (%s, %s)",
                       (first_bay, station_id, second_bay, station_id, other_bay, other_station))

            def record(bay, starts, status):
                slot, booking = uuid4(), uuid4()
                db.execute("INSERT INTO booking_slots (id, charger_id, starts_at) VALUES (%s, %s, %s)", (slot, bay, starts))
                db.execute("""
                    INSERT INTO bookings (id, slot_id, driver_id, vehicle_id, request_id, status, amount_paise, commission_paise,
                        hold_expires_at, confirmed_at, release_eligible_at, snapshot)
                    VALUES (%s, %s, %s, %s, %s, %s, 40000, 4000, %s, %s, %s, %s)
                """, (booking, slot, demo_id("driver"), demo_id("vehicle"), uuid4(), status, starts,
                      None if status == "pending_payment" else starts, starts + timedelta(hours=6), snapshot))
                return starts, booking

            past = [record(first_bay if index % 2 == 0 else second_bay, past_start + timedelta(minutes=index // 2),
                           "cancelled" if index == 0 else "completed") for index in range(103)]
            upcoming = [record(first_bay, ongoing + timedelta(hours=index), "confirmed") for index in range(27)]
            record(second_bay, ongoing, "pending_payment")
            foreign = record(other_bay, past_start, "completed")[1]
            db.execute("INSERT INTO booking_refunds (booking_id, amount_paise, reason) VALUES (%s, 40000, 'Synthetic refund')",
                       (past[0][1],))
            db.execute("""
                INSERT INTO complaints (id, booking_id, category, description, status, assigned_to)
                VALUES (%s, %s, 'charger_fault', 'Synthetic complaint', 'resolved', 'operator')
            """, (uuid4(), past[2][1]))

        def history(**filters):
            return self.call(path + "?" + urlencode({"station_id": station_id, **filters}), operator)

        def ids(page):
            return [booking["id"] for booking in page["bookings"]]

        first = history()
        self.assertEqual(ids(first["upcoming"]), [str(booking) for _, booking in upcoming[:25]])
        later = history(upcoming_cursor=first["upcoming"]["next_cursor"])
        self.assertEqual(ids(later["upcoming"]), [str(booking) for _, booking in upcoming[25:]])
        self.assertEqual(ids(later["past"]), ids(first["past"]))
        self.assertIsNone(later["upcoming"]["next_cursor"])
        for order, descending in (("newest", True), ("oldest", False)):
            page = history(sort=order)
            found = []
            for _ in range(5):
                found.extend(ids(page["past"]))
                self.assertEqual(ids(page["upcoming"]), ids(first["upcoming"]))
                cursor = page["past"]["next_cursor"]
                if cursor is None:
                    break
                page = history(sort=order, past_cursor=cursor)
            self.assertEqual(found, [str(booking) for _, booking in sorted(past, reverse=descending)])

        boundary = history(from_date="2025-07-02", to_date="2025-07-02", charger_id=second_bay)
        self.assertEqual(ids(boundary["past"]), [str(past[1][1])])
        refunded = history(status="cancelled", payment_status="refunded", complaint_status="none")
        self.assertEqual(ids(refunded["past"]), [str(past[0][1])])
        resolved = history(status="completed", payment_status="test_paid", complaint_status="resolved")
        self.assertEqual(ids(resolved["past"]), [str(past[2][1])])
        self.assertEqual(resolved["past"]["bookings"][0]["driver_first_name"], "Aditi")
        self.assertTrue(resolved["past"]["bookings"][0]["driver_phone_masked"].startswith("•••• "))
        self.assertEqual(ids(history(station_id=other_station)["past"]), [])
        self.call(f"/operator/bookings/{foreign}", operator, expected=404)
        self.assertEqual(ids(self.call(path, other["token"])["past"]), [str(foreign)])
        self.assertEqual(len(self.call(f"/operator/bookings?station_id={station_id}", operator)), 100)

    def check_driver_booking_history(self):
        admin = self.call("/auth/password", payload={"role": "admin", "email": "admin@chargelink.test",
                                                    "password": "admin-demo-only"})["token"]
        operator = self.call("/auth/password", payload={"role": "operator", "email": "operator@chargelink.test",
                                                       "password": "operator-demo-only"})["token"]
        driver, other = [self.call("/auth/driver/signup", payload={"display_name": "History Driver",
            "email": f"{name}@example.test", "password": "sample-driver-password"}, expected=201)
            for name in ("driver-history", "other-history")]
        token, driver_id = driver["token"], driver["account"]["id"]
        other_id = other["account"]["id"]
        path = "/driver/bookings/history"
        admin_path = f"/admin/accounts/{driver_id}/history"
        self.call(path, expected=401)
        for forbidden in (admin, operator):
            self.call(path, forbidden, expected=403)
        for forbidden in (token, operator, other["token"]):
            self.call(admin_path, forbidden, expected=403)
        self.call(f"/admin/accounts/{demo_id('operator')}/history", admin, expected=404)
        self.call(path + "?cursor=invalid", token, expected=422)
        self.call(path + "?from_date=2025-07-03&to_date=2025-07-02", token, expected=422)
        self.call(admin_path + "?booking_cursor=invalid", admin, expected=422)

        station_id, first_bay, second_bay, other_bay = uuid4(), uuid4(), uuid4(), uuid4()
        vehicle, other_vehicle = uuid4(), uuid4()
        boundary = datetime(2025, 7, 2, 18, 29, tzinfo=UTC)
        now = datetime.now(UTC)
        snapshot = Jsonb({"station_name": "Driver history regression", "address": "Synthetic private address",
            "public_location": "Synthetic area", "station_type": "private", "charger_type": "DC", "connector_type": "CCS2",
            "power_kw": 30, "vehicle": "History EV", "vehicle_registration": "HISTORY-001", "latitude": 18.5, "longitude": 73.8})
        records = []
        with connect() as db:
            db.execute("INSERT INTO stations (id, operator_id) VALUES (%s, %s)", (station_id, demo_id("operator")))
            db.execute("INSERT INTO chargers (id, station_id) VALUES (%s, %s), (%s, %s), (%s, %s)",
                       (first_bay, station_id, second_bay, station_id, other_bay, station_id))
            for identity, vehicle_id in ((driver_id, vehicle), (other_id, other_vehicle)):
                db.execute("""
                    INSERT INTO vehicles (id, driver_id, make, model, registration_number, battery_kwh, connector_type)
                    VALUES (%s, %s, 'History', 'EV', 'HISTORY-001', 40, 'CCS2')
                """, (vehicle_id, identity))

            def record(bay, starts, status, *, identity=driver_id, vehicle_id=vehicle, hold_until=None):
                slot, booking = uuid4(), uuid4()
                created = starts - timedelta(days=1)
                db.execute("INSERT INTO booking_slots (id, charger_id, starts_at) VALUES (%s, %s, %s)", (slot, bay, starts))
                db.execute("""
                    INSERT INTO bookings (id, slot_id, driver_id, vehicle_id, request_id, status, amount_paise, commission_paise,
                        hold_expires_at, confirmed_at, created_at, release_eligible_at, snapshot)
                    VALUES (%s, %s, %s, %s, %s, %s, 40000, 4000, %s, %s, %s, %s, %s)
                """, (booking, slot, identity, vehicle_id, uuid4(), status, hold_until or starts,
                      None if status == "pending_payment" else created, created, starts + timedelta(hours=6), snapshot))
                if identity == driver_id:
                    records.append((starts, created, booking))
                return booking

            completed = [record(first_bay if index % 2 == 0 else second_bay, boundary + timedelta(minutes=index // 2),
                                "completed") for index in range(103)]
            expired = record(first_bay, boundary - timedelta(minutes=1), "pending_payment")
            active_hold = record(first_bay, now + timedelta(days=1), "pending_payment", hold_until=now + timedelta(minutes=15))
            foreign = record(other_bay, boundary, "completed", identity=other_id, vehicle_id=other_vehicle)
            for booking in completed[:27]:
                complaint = uuid4()
                db.execute("""
                    INSERT INTO complaints (id, booking_id, category, description, status) VALUES (%s, %s, 'charger_fault', 'Sample issue', 'resolved')
                """, (complaint, booking))
                db.execute("INSERT INTO complaint_events (id, complaint_id, actor_id, action) VALUES (%s, %s, %s, 'raised')",
                           (uuid4(), complaint, driver_id))

        def history(**filters):
            return self.call(path + "?" + urlencode(filters), token)

        def ids(page):
            return [item["id"] for item in page["bookings"]]

        for order, descending in (("newest", True), ("oldest", False)):
            page = history(sort=order, q="HISTORY-001")
            found = []
            for _ in range(5):
                found.extend(ids(page))
                if page["next_cursor"] is None:
                    break
                page = history(sort=order, q="HISTORY-001", cursor=page["next_cursor"])
            self.assertIsNone(page["next_cursor"])
            self.assertEqual(found, [str(booking) for _, _, booking in sorted(records, reverse=descending)])
            self.assertNotIn(str(foreign), found)
        self.assertEqual(ids(history(q=str(completed[0]))), [str(completed[0])])
        self.assertEqual(len(history(status="completed", from_date="2025-07-02", to_date="2025-07-02")["bookings"]), 2)
        expired_page = history(status="expired")
        self.assertEqual(ids(expired_page), [str(expired)])
        self.assertEqual(expired_page["bookings"][0]["station_location"], "Synthetic area")
        self.assertIsNone(expired_page["bookings"][0]["latitude"])
        self.assertEqual(ids(history(status="pending_payment")), [str(active_hold)])
        self.assertEqual(ids(self.call(path, other["token"])), [str(foreign)])
        self.assertEqual(len(self.call("/driver/bookings", token)), 100)

        first = self.call(admin_path, admin)
        self.assertEqual(ids(first["bookings"]), ids(history()))
        self.assertEqual(len(first["payments"]["entries"]), 25)
        self.assertEqual(len(first["complaints"]), 25)
        self.assertEqual(first["next_complaint_offset"], 25)
        second = self.call(admin_path + "?" + urlencode({"booking_cursor": first["bookings"]["next_cursor"],
            "payment_cursor": first["payments"]["older_cursor"], "complaint_offset": first["next_complaint_offset"]}), admin)
        self.assertFalse(set(ids(first["bookings"])) & set(ids(second["bookings"])))
        self.assertEqual(len(second["complaints"]), 2)
        self.assertIsNone(second["next_complaint_offset"])
        self.assertTrue(all(len(row["events"]) == 1 for row in second["complaints"]))
        booking_only = self.call(admin_path + "?" + urlencode({"booking_cursor": first["bookings"]["next_cursor"]}), admin)
        self.assertEqual(booking_only["payments"], first["payments"])
        self.assertEqual(booking_only["complaints"], first["complaints"])
        detail = self.call(f"/admin/accounts/{driver_id}?include_history=false", admin)
        self.assertEqual(detail["booking_count"], len(records))
        self.assertNotIn("bookings", detail)
        self.assertEqual(len(self.call(f"/admin/accounts/{driver_id}", admin)["bookings"]), 100)

    def check_technical_verification(self):
        tokens = {role: self.call("/auth/password", payload={"role": role, "email": f"{role}@chargelink.test",
                                                           "password": f"{role}-demo-only"})["token"]
                  for role in ("admin", "operator", "driver")}
        admin, operator, driver = (tokens[role] for role in ("admin", "operator", "driver"))
        settings = self.call("/admin/verification/settings", admin)
        self.call("/admin/verification/settings", admin, {**settings, "auto_decisions": True, "audit_percent": 0,
                  "required_authorized_documents": [], "operator_explanation_detail": "summary", "max_auto_chargers": 3}, method="PUT")
        station_id = str(demo_id("station"))
        station_path = f"/operator/stations/{station_id}"
        day = datetime.now(ZoneInfo("Asia/Kolkata")).date() + timedelta(days=1)
        bad = {**charger("technical-bad", 120, 1_500_000, day.weekday()), "charger_type": "AC", "connector_type": "CHAdeMO"}
        good = charger("technical-good", 50, 50000, day.weekday())
        bad_id, good_id = self.call(station_path + "/chargers/batch", operator, {"chargers": [bad, good]}, expected=201)["ids"]
        with connect() as db:
            pending = db.execute("SELECT count(*) AS count FROM listing_verifications WHERE outcome = 'pending'").fetchone()["count"]
        self.verify(pending)
        listing = next(row for row in self.call("/operator/stations", operator) if row["id"] == station_id)
        revisions = {row["id"]: row["revision_id"] for row in listing["chargers"]}
        review = next(row for row in self.call("/admin/reviews", admin) if row["id"] == revisions[bad_id])
        self.assertEqual(review["verification_outcome"], "manual")
        self.assertCountEqual([check["check_type"] for check in review["technical_checks"] if check["outcome"] == "manual"],
                              ["connector_mode", "hourly_rate", "power_range"])
        visible = {bay["id"] for bay in self.call(f"/driver/stations/{station_id}", driver)["chargers"]}
        self.assertIn(good_id, visible)
        self.assertNotIn(bad_id, visible)
        evidence = next(row for row in self.call(station_path + "/evidence", operator) if row["id"] == revisions[bad_id])
        self.assertIn("Listing specifications, location or gallery evidence require manual review.", evidence["findings"])
        records = self.call("/admin/verification", admin)
        approved = next(row for row in records if row["charger_revision_id"] == revisions[good_id])
        self.assertEqual([check["outcome"] for check in approved["technical_checks"]], ["pass", "pass", "pass"])

        customer = self.call("/auth/driver/signup", payload={"display_name":"Snapshot Driver", "email":"vehicle-snapshot@example.test",
                             "password":"sample-driver-password"}, expected=201)["token"]
        vehicle_fields = {"make":"Sample", "model":"EV", "registration_number":"TEST-SNAPSHOT", "connector_type":"CCS2",
                          "battery_kwh":48, "max_ac_kw":7.2, "max_dc_kw":80, "is_default":True}
        vehicle = self.call("/driver/vehicles", customer, vehicle_fields, expected=201)
        slots = self.call(f"/driver/chargers/{good_id}/slots?day={day}", customer)
        booking = self.call("/driver/bookings", customer, {"charger_id":good_id, "vehicle_id":vehicle["id"],
                            "starts_at":slots[0]["starts_at"], "request_id":str(uuid4())}, expected=201)
        self.assertEqual((booking["vehicle_battery_kwh"], booking["vehicle_max_ac_kw"], booking["vehicle_max_dc_kw"]), (48, 7.2, 80))
        self.call(f"/driver/vehicles/{vehicle['id']}", customer, {**vehicle_fields, "battery_kwh":60, "max_dc_kw":100}, method="PATCH")
        old_booking = self.call(f"/driver/bookings/{booking['id']}", customer)
        self.assertEqual((old_booking["vehicle_battery_kwh"], old_booking["vehicle_max_dc_kw"]), (48, 80))
        self.assertTrue(any("held until" in row["message"] and "IST" in row["message"] for row in self.call("/notifications", customer)))

        newcomer = self.call("/auth/operator/signup", payload={"display_name":"Technical Reviewer", "company":"Verification Test",
                             "operator_type":"authorized", "email":"technical-operator@example.test", "password":"sample-operator-password"}, expected=201)["token"]
        first_id = self.call("/operator/stations", newcomer, {"station":station("TechnicalFirst"),
                             "chargers":[charger("technical-first", 30, 30000, 0)]}, expected=201)["id"]
        self.verify(2)
        first_station = next(row for row in self.call("/operator/stations", newcomer) if row["id"] == first_id)
        self.call(f"/admin/reviews/station/{first_station['revision_id']}", admin, {"action":"approve"}, expected=204)
        copied = {**station("TechnicalDuplicate"), "latitude":listing["latitude"], "longitude":listing["longitude"], "photos":[photo(1,"red")]}
        duplicate_id = self.call("/operator/stations", newcomer, {"station":copied,
                                 "chargers":[charger("technical-duplicate", 30, 30000, 0)]}, expected=201)["id"]
        self.verify(2)
        duplicate = next(row for row in self.call("/operator/stations", newcomer) if row["id"] == duplicate_id)
        review = next(row for row in self.call("/admin/reviews", admin) if row["id"] == duplicate["revision_id"])
        self.assertEqual(review["verification_outcome"], "manual")
        self.assertEqual({check["check_type"] for check in review["technical_checks"] if check["outcome"] == "manual"},
                         {"duplicate_location", "duplicate_gallery"})
        self.assertEqual(self.call("/driver/stations?place=TechnicalDuplicate", driver), [])
        trail = self.call("/admin/audit/history?" + urlencode({"target_id":duplicate["revision_id"], "source":"ai"}), admin)["entries"]
        self.assertTrue(any(event["data"].get("technical_checks") for event in trail))

    def check_complaint_photos_and_charger_retirement(self):
        tokens = {role: self.call("/auth/password", payload={"role": role, "email": f"{role}@chargelink.test",
                                                           "password": f"{role}-demo-only"})["token"]
                  for role in ("admin", "operator", "driver")}
        admin, operator, driver = (tokens[role] for role in ("admin", "operator", "driver"))
        other_operator = self.call("/auth/operator/signup", payload={"display_name": "Other Retirement Operator",
            "company": "Retirement test", "operator_type": "authorized", "email": "retire-other@example.test",
            "password": "sample-operator-password"}, expected=201)["token"]
        other_driver = self.call("/auth/driver/signup", payload={"display_name": "Other Complaint Driver",
            "email": "complaint-other@example.test", "password": "sample-driver-password"}, expected=201)["token"]
        station_id = str(demo_id("station"))
        station_path = f"/operator/stations/{station_id}"
        day = datetime.now(ZoneInfo("Asia/Kolkata")).date() + timedelta(days=1)
        fields = charger("retirement", 45, 40000, day.weekday())
        bay = self.call(station_path + "/chargers", operator, fields, expected=201)["id"]
        retire_path = f"/operator/chargers/{bay}/retire"
        reason = {"reason": "Synthetic equipment retirement"}
        self.call(retire_path, driver, reason, expected=403)
        self.call(retire_path, other_operator, reason, expected=404)
        self.call(retire_path, operator, reason, expected=409)
        self.verify(1)
        listing = next(row for row in self.call("/operator/stations", operator) if row["id"] == station_id)
        revision = next(row for row in listing["chargers"] if row["id"] == bay)
        if revision["approval_status"] != "approved":
            self.call(f"/admin/reviews/charger/{revision['revision_id']}", admin, {"action": "approve"}, expected=204)
        slots = self.call(f"/driver/chargers/{bay}/slots?day={day}", driver)

        def hold(index, paid=False):
            booking = self.call("/driver/bookings", driver, {"charger_id": bay, "vehicle_id": str(demo_id("vehicle")),
                "starts_at": slots[index]["starts_at"], "request_id": str(uuid4())}, expected=201)["id"]
            if paid:
                self.call(f"/driver/bookings/{booking}/test-payment", driver, {"result": "success", "request_id": str(uuid4())})
            return booking

        historical = hold(0, paid=True)
        confirmed = hold(1, paid=True)
        pending = hold(2)
        with connect() as db:
            db.execute("UPDATE booking_slots SET starts_at = now() - interval '2 hours' WHERE id = (SELECT slot_id FROM bookings WHERE id = %s)",
                       (historical,))
            db.execute("UPDATE bookings SET release_eligible_at = now() + interval '4 hours' WHERE id = %s", (historical,))
        complaint_path = f"/driver/bookings/{historical}/complaint"
        first, second = (dict(photo(slot, color)) for slot, color in ((1, "yellow"), (2, "purple")))
        first.pop("slot")
        second.pop("slot")
        report = {"category": "charger_fault", "description": "Synthetic complaint evidence"}
        self.call(complaint_path, driver, {**report, "photos": [first] * 5}, expected=422)
        self.call(complaint_path, driver, {**report, "photos": [first, {**second, "base64": "aW52YWxpZA=="}]}, expected=422)
        self.assertEqual(self.call(f"/complaints?booking_id={historical}", driver), [])
        complaint = self.call(complaint_path, driver, {**report, "photos": [first, second]}, expected=201)["id"]
        self.call(complaint_path, driver, report, expected=409)
        for actor in (driver, operator, admin):
            item = self.call(f"/complaints?booking_id={historical}", actor)[0]
            self.assertEqual([row["filename"] for row in item["photos"]], [first["filename"], second["filename"]])
            self.assertTrue(all(row["has_preview"] for row in item["photos"]))
            preview = self.call(f"/complaints/{complaint}/photos/2?preview=true", actor, binary=True)
            with Image.open(BytesIO(preview)) as image:
                self.assertEqual(len(image.getexif()), 0)
            original = self.call(f"/complaints/{complaint}/photos/1", actor, binary="application/octet-stream")
            self.assertEqual(original, base64.b64decode(first["base64"]))
            self.assertEqual(self.call(f"/complaints/{complaint}/photo", actor, binary="application/octet-stream"), original)
        for actor in (other_driver, other_operator):
            self.call(f"/complaints/{complaint}/photos/1?preview=true", actor, expected=404)
            self.call(f"/complaints/{complaint}/photos/1", actor, expected=404)
        self.call(f"/complaints/{complaint}/photos/1", expected=401)
        self.call(f"/complaints/{complaint}/photos/4", driver, expected=404)
        detail = self.call(f"/operator/bookings/{historical}", operator)
        self.assertEqual(len(detail["complaint"]["photos"]), 2)

        self.call(retire_path, operator, reason, expected=409)
        self.assertEqual(self.call(f"/driver/bookings/{pending}", driver)["status"], "pending_payment")
        self.call(f"/operator/bookings/{confirmed}/cancel", operator,
                  {"category": "charger_fault", "reason": "Synthetic equipment replacement"}, expected=204)
        before = self.call(f"/driver/bookings/{historical}", driver)
        self.call(retire_path, operator, reason, expected=204)
        self.call(retire_path, operator, reason, expected=204)
        self.assertEqual(self.call(f"/driver/bookings/{pending}", driver)["status"], "expired")
        self.call(f"/driver/bookings/{pending}/test-payment", driver,
                  {"result": "success", "request_id": str(uuid4())}, expected=409)
        self.call(f"/operator/chargers/{bay}/availability/active", operator, {}, expected=409)
        self.call(f"/driver/chargers/{bay}/slots?day={day}", driver, expected=404)
        self.call("/driver/bookings", driver, {"charger_id": bay, "vehicle_id": str(demo_id("vehicle")),
                  "starts_at": slots[3]["starts_at"], "request_id": str(uuid4())}, expected=404)
        listing = next(row for row in self.call("/operator/stations", operator) if row["id"] == station_id)
        self.assertNotIn(bay, {row["id"] for row in listing["chargers"]})
        self.assertIn(bay, {row["id"] for row in listing["retired_chargers"]})
        self.assertNotIn(bay, {row["id"] for row in self.call(f"/driver/stations/{station_id}", driver)["chargers"]})
        self.assertEqual(self.call(f"/driver/bookings/{historical}", driver), before)
        self.assertEqual(self.call(f"/operator/bookings/{historical}", operator)["complaint"]["photos"], detail["complaint"]["photos"])
        self.assertEqual(self.call(f"/driver/bookings/{confirmed}", driver)["refund_paise"], 40000)
        account = self.call(f"/admin/accounts/{demo_id('operator')}", admin)
        admin_station = next(row for row in account["stations"] if row["id"] == station_id)
        self.assertTrue(next(row for row in admin_station["chargers"] if row["id"] == bay)["archived_at"])
        self.assertIn(revision["revision_id"], admin_station["charger_approvals"])
        events = self.call(f"/admin/audit/history?target_id={bay}", admin)["entries"]
        self.assertEqual([event["action"] for event in events], ["charger_retired"])
        self.call(f"/admin/approvals/charger/{revision['revision_id']}/revoke", admin,
                  {"reason": "Synthetic historical approval review"}, expected=204)
        self.assertEqual(self.call(f"/driver/bookings/{historical}", driver), before)
        self.call(f"/operator/chargers/{bay}/availability/active", operator, {}, expected=409)

    def check_account_security(self):
        old_password, new_password = "sample-security-password", "updated-security-password"
        user_agent = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/130.0 Safari/537.36"
        base = "/auth/security"
        self.call(base, expected=401)
        shared = {}
        for role in ("driver", "operator", "admin"):
            session = self.call("/auth/password", payload={"role": role, "email": f"{role}@chargelink.test",
                                                            "password": f"{role}-demo-only"})
            token = session["token"]
            shared[role] = token
            self.assertFalse(self.call(base, token)["can_change_password"])
            self.call("/auth/password/change", token, {"current_password": f"{role}-demo-only", "new_password": new_password}, expected=409)

        self.call("/auth/driver/signup", payload={"display_name": "Security Driver", "email": "security-driver@example.test",
                                                 "password": old_password}, expected=201)
        self.call("/auth/operator/signup", payload={"display_name": "Security Operator", "company": "Security test",
                  "operator_type": "authorized", "email": "security-operator@example.test", "password": old_password}, expected=201)
        with connect() as db:
            provisioned = provision_admin(db, email="Security-Admin@example.test", display_name="Security Admin", password=old_password)
            saved = db.execute("SELECT role, email, demo_only, password_hash FROM accounts WHERE id = %s", (provisioned,)).fetchone()
            self.assertEqual((saved["role"], saved["email"], saved["demo_only"]), ("admin", "security-admin@example.test", False))
            self.assertTrue(password_hash.verify(old_password, saved["password_hash"]))
            self.assertNotEqual(saved["password_hash"], old_password)
            for email in ("security-admin@example.test", "security-driver@example.test", "admin@chargelink.test"):
                with self.assertRaises(ValueError):
                    provision_admin(db, email=email, display_name="Duplicate", password=old_password)
            with self.assertRaises(ValueError):
                provision_admin(db, email="invalid-admin@example.test", display_name="Invalid", password="short")
            self.assertIsNotNone(db.execute("SELECT 1 FROM audit_log WHERE action = 'admin_account_provisioned' AND target_id = %s",
                                           (provisioned,)).fetchone())

        def login(role, password=old_password, expected=200):
            return self.call("/auth/password", payload={"role": role, "email": f"security-{role}@example.test",
                                                       "password": password}, expected=expected, user_agent=user_agent)

        foreign_session = next(item for item in self.call(base, shared["admin"])["sessions"] if item["current"])["id"]
        for role in ("driver", "operator", "admin"):
            first, second = login(role), login(role)
            token, other_token = first["token"], second["token"]
            security = self.call(base, token)
            self.assertTrue(security["can_change_password"])
            self.assertIsNotNone(security["last_signed_in_at"])
            self.assertNotIn("token_hash", json.dumps(security))
            current = next(item for item in security["sessions"] if item["current"])
            other_id = next(item for item in self.call(base, other_token)["sessions"] if item["current"])["id"]
            self.assertEqual(current["client_label"], "Chrome on macOS")
            self.call(f"/auth/sessions/{foreign_session}", token, method="DELETE", expected=404)
            self.call(f"/auth/sessions/{current['id']}", token, method="DELETE", expected=409)
            self.call(f"/auth/sessions/{other_id}", token, method="DELETE", expected=204)
            self.call("/me", other_token, expected=401)
            another = login(role)["token"]

            self.call("/auth/password/change", token, {"current_password": "incorrect", "new_password": new_password}, expected=422)
            self.call("/auth/password/change", token, {"current_password": old_password, "new_password": "short"}, expected=422)
            self.call("/auth/password/change", token, {"current_password": old_password, "new_password": old_password}, expected=422)
            self.call("/me", token)
            changed = self.call("/auth/password/change", token, {"current_password": old_password, "new_password": new_password})
            self.call("/me", token, expected=401)
            self.call("/me", another, expected=401)
            login(role, expected=401)
            replacement = changed["token"]
            rotated_security = self.call(base, replacement)
            self.assertEqual(len(rotated_security["sessions"]), 1)
            self.assertIsNotNone(rotated_security["password_changed_at"])
            self.assertEqual(rotated_security["sessions"][0]["client_label"], "Chrome on macOS")
            second_new = login(role, password=new_password)["token"]
            self.call("/auth/sessions", replacement, method="DELETE", expected=204)
            self.call("/me", replacement, expected=401)
            self.call("/me", second_new, expected=401)
            with connect() as db:
                saved = db.execute("SELECT password_hash FROM accounts WHERE id = %s", (first["account"]["id"],)).fetchone()
                self.assertTrue(password_hash.verify(new_password, saved["password_hash"]))
                events = db.execute("SELECT action, reason, data FROM audit_log WHERE actor_id = %s", (first["account"]["id"],)).fetchall()
                self.assertTrue({"account_password_changed", "account_session_revoked", "account_sessions_revoked"} <= {row["action"] for row in events})
                self.assertNotIn(new_password, str(events))
                self.assertNotIn(old_password, str(events))
        for role, token in shared.items():
            self.call("/me", token)
        self.call("/auth/session", shared["admin"], method="DELETE", expected=204)
        self.call("/me", shared["admin"], expected=401)
        with connect() as db:
            self.assertIsNotNone(db.execute("SELECT 1 FROM audit_log WHERE action = 'account_signed_out' AND actor_id = %s",
                                           (demo_id("admin"),)).fetchone())


if __name__ == "__main__":
    unittest.main()
