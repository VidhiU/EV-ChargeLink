import base64
import json
import os
import secrets
import socket
import subprocess
import sys
import time
import unittest
from io import BytesIO
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen
from uuid import uuid4
from unittest.mock import patch

import psycopg
from PIL import Image
from psycopg import sql

from app.database import connect
from app.migrate import migrate
from app.seed import seed
from app.verification import run_verification


def proof(kind, reference):
    return {"document_type": kind, "filename": f"{kind}.txt",
            "base64": base64.b64encode(f"CHARGELINK DEMO: PASS\n{reference}".encode()).decode()}


def station(name):
    return {"name": name, "station_type": "authorized", "address": "Sample address", "public_area": name,
            "latitude": 18.51, "longitude": 73.81,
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
    def call(self, path, token=None, payload=None, expected=200, method=None, binary=False):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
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
                self.assertEqual(response.headers["Content-Type"], "image/jpeg")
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
                        finally:
                            server.terminate()
                            server.wait(timeout=15)
            finally:
                manager.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(database)))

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


if __name__ == "__main__":
    unittest.main()
