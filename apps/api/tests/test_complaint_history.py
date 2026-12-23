import unittest
from csv import DictReader
from datetime import UTC, date, datetime, timedelta
from io import StringIO
from uuid import uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from app.database import connect
from app.operations import ComplaintHistoryFilters, PaymentLedgerFilters, complaints, payment_csv_chunks, payment_ledger_params, payment_records
from app.seed import demo_id


class ComplaintHistoryTests(unittest.TestCase):
    def test_history_pagination_filters_and_role_visibility(self):
        prefix = f"Complaint fixture {uuid4().hex}"
        timestamps = datetime(2025, 7, 1, 18, tzinfo=UTC)
        identities = {role: {"id": demo_id(role), "role": role} for role in ("operator", "driver", "admin")}
        driver, operator, admin = (identities[role] for role in ("driver", "operator", "admin"))
        with connect() as db, db.transaction(force_rollback=True):
            other_driver, other_operator, other_vehicle = uuid4(), uuid4(), uuid4()
            for account_id, role in ((other_driver, "driver"), (other_operator, "operator")):
                db.execute("""
                    INSERT INTO accounts (id, role, display_name, email, password_hash)
                    VALUES (%s, %s, 'History fixture', %s, 'synthetic fixture')
                """, (account_id, role, f"{account_id}@example.test"))
            db.execute("INSERT INTO operator_profiles (account_id, name, operator_type) VALUES (%s, 'History fixture', 'authorized')",
                       (other_operator,))
            db.execute("""
                INSERT INTO vehicles (id, driver_id, make, model, registration_number, battery_kwh, connector_type)
                VALUES (%s, %s, 'Synthetic', 'EV', 'TEST', 40, 'CCS2')
            """, (other_vehicle, other_driver))

            def charger(owner):
                station, bay = uuid4(), uuid4()
                db.execute("INSERT INTO stations (id, operator_id) VALUES (%s, %s)", (station, owner))
                db.execute("INSERT INTO chargers (id, station_id) VALUES (%s, %s)", (bay, station))
                return station, bay

            station_a, charger_a = charger(operator["id"])
            station_b, charger_b = charger(other_operator)

            def record(index, driver_id, vehicle_id, bay, status="raised", assignee="operator", category="charger_fault"):
                slot, booking, complaint = uuid4(), uuid4(), uuid4()
                created = timestamps + timedelta(minutes=index)
                db.execute("INSERT INTO booking_slots (id, charger_id, starts_at) VALUES (%s, %s, %s)", (slot, bay, created))
                db.execute("""
                    INSERT INTO bookings (id, slot_id, driver_id, vehicle_id, request_id, status, amount_paise,
                        commission_paise, hold_expires_at, confirmed_at, release_eligible_at, snapshot)
                    VALUES (%s, %s, %s, %s, %s, 'confirmed', 50000, 5000, %s, %s, %s, %s)
                """, (booking, slot, driver_id, vehicle_id, uuid4(), created, created, created + timedelta(hours=6),
                      Jsonb({"station_name": prefix})))
                db.execute("""
                    INSERT INTO complaints (id, booking_id, category, description, status, assigned_to, created_at)
                    VALUES (%s, %s, %s, 'Synthetic complaint', %s, %s, %s)
                """, (complaint, booking, category, status, assignee, created))
                db.execute("""
                    INSERT INTO complaint_events (id, complaint_id, actor_id, action, created_at)
                    VALUES (%s, %s, %s, 'raised', %s), (%s, %s, %s, 'review', %s)
                """, (uuid4(), complaint, driver_id, created, uuid4(), complaint, operator["id"], created + timedelta(seconds=1)))
                return complaint, booking

            main = [record(index, driver["id"], demo_id("vehicle"), charger_a) for index in range(101)]
            other_at_a = record(101, other_driver, other_vehicle, charger_a, "under_review", "admin", "other")
            driver_at_b = record(102, driver["id"], demo_id("vehicle"), charger_b, "resolved", "operator", "operator_unavailable")
            other_at_b = record(103, other_driver, other_vehicle, charger_b)

            def search(actor, **filters):
                return complaints(actor, db, ComplaintHistoryFilters(q=prefix, **filters))

            for actor, expected_count in ((driver, 102), (operator, 102), (admin, 104)):
                pages = [search(actor, limit=25, offset=offset) for offset in range(0, 125, 25)]
                found = [item for page in pages for item in page]
                self.assertEqual(len(found), expected_count)
                self.assertEqual(len({item.id for item in found}), expected_count)
                self.assertEqual(len(found[-1].events), 2)
                self.assertEqual([event.action for event in found[-1].events], ["raised", "review"])
            self.assertNotIn(other_at_a[0], {item.id for item in search(driver, limit=100)})
            self.assertNotIn(driver_at_b[0], {item.id for item in search(operator, limit=100)})
            self.assertEqual(search(admin, assigned_to="admin", status="under_review", category="other")[0].id, other_at_a[0])
            self.assertEqual(search(driver, status="resolved")[0].id, driver_at_b[0])
            self.assertEqual(len(search(admin, from_date=date(2025, 7, 1), to_date=date(2025, 7, 1))), 30)
            self.assertEqual(len(search(admin, from_date=date(2025, 7, 2), to_date=date(2025, 7, 2))), 74)
            self.assertEqual(search(admin, booking_id=other_at_b[1])[0].id, other_at_b[0])
            self.assertEqual(complaints(admin, db, ComplaintHistoryFilters(q=str(other_at_b[1])))[0].id, other_at_b[0])
            self.assertEqual(len(search(operator, station_id=station_a)), 102)
            with self.assertRaises(HTTPException) as denied:
                search(operator, station_id=station_b)
            self.assertEqual(denied.exception.status_code, 404)
            with self.assertRaises(HTTPException) as invalid:
                search(admin, from_date=date(2025, 7, 2), to_date=date(2025, 7, 1))
            self.assertEqual(invalid.exception.status_code, 422)

            for pair, actor in ((main[0], operator), (main[1], admin), (other_at_b, {"id": other_operator})):
                db.execute("""
                    UPDATE bookings SET status = 'cancelled', cancelled_at = now(), cancellation_reason = 'Synthetic cancellation'
                    WHERE id = %s
                """, (pair[1],))
                db.execute("INSERT INTO booking_refunds (booking_id, amount_paise, reason) VALUES (%s, 50000, 'Synthetic cancellation')", (pair[1],))
                db.execute("""
                    INSERT INTO audit_log (id, actor_id, actor_type, action, target_id, reason)
                    VALUES (%s, %s, 'user', 'booking_cancelled', %s, 'Synthetic cancellation')
                """, (uuid4(), actor["id"], pair[1]))

            def payments(owner, cancellation):
                filters = PaymentLedgerFilters(state="refunded", cancellation=cancellation)
                return {item.id: item for item in payment_records(db, owner, filters, 250, 0)
                        if item.station_name == prefix}

            self.assertEqual(set(payments(operator["id"], "any")), {main[0][1], main[1][1]})
            self.assertEqual(set(payments(None, "operator")), {main[0][1], other_at_b[1]})
            admin_cancellations = payments(None, "admin")
            self.assertEqual(set(admin_cancellations), {main[1][1]})
            self.assertEqual(admin_cancellations[main[1][1]].cancelled_by_role, "admin")
            self.assertIsNotNone(admin_cancellations[main[1][1]].cancelled_at)

            def export(owner, **options):
                params = payment_ledger_params(owner, PaymentLedgerFilters(**options))
                csv = "".join(payment_csv_chunks(db, params))
                self.assertTrue(csv.startswith("\ufeff"))
                return [row for row in DictReader(StringIO(csv.removeprefix("\ufeff"))) if row["Station"] == prefix]

            second_day = {"from_date": date(2025, 7, 2), "to_date": date(2025, 7, 2)}
            operator_rows = export(operator["id"], **second_day, state="held")
            self.assertEqual(len(operator_rows), 72)
            self.assertTrue(all(row["Operator ID"] == str(operator["id"]) for row in operator_rows))
            self.assertEqual(operator_rows[-1]["Confirmed at (IST)"], "2025-07-02T00:00:00+05:30")
            self.assertEqual(operator_rows[-1]["Booking ID"], str(main[30][1]))
            self.assertEqual(len(export(None, **second_day)), 74)
            page = payment_records(db, operator["id"], PaymentLedgerFilters(**second_day, state="held"), 25, 25)
            self.assertEqual([row["Booking ID"] for row in operator_rows[25:50]], [str(row.id) for row in page])

            reason = '  =1+1, "test"\nCancellation sample'
            db.execute("UPDATE bookings SET cancellation_reason = %s WHERE id = %s", (reason, main[0][1]))
            operator_cancel = export(operator["id"], state="refunded", cancellation="operator")
            self.assertEqual(len(operator_cancel), 1)
            self.assertEqual(operator_cancel[0]["Booking ID"], str(main[0][1]))
            self.assertEqual(operator_cancel[0]["Cancellation reason"], "'" + reason)
            self.assertEqual(operator_cancel[0]["Cancelled by"], "operator")
            self.assertEqual(operator_cancel[0]["Gross (paise)"], "50000")
            self.assertEqual(operator_cancel[0]["Commission (paise)"], "5000")
            self.assertEqual(operator_cancel[0]["Operator share (paise)"], "45000")
            self.assertEqual(operator_cancel[0]["Refund amount (paise)"], "50000")
            self.assertEqual({row["Booking ID"] for row in export(None, state="refunded", cancellation="operator")},
                             {str(main[0][1]), str(other_at_b[1])})
            with self.assertRaises(HTTPException) as invalid_export:
                export(None, from_date=date(2025, 7, 2), to_date=date(2025, 7, 1))
            self.assertEqual(invalid_export.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()
