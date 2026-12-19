import unittest
from uuid import uuid4

from fastapi import HTTPException

from app.bookings import discover_stations, station_details
from app.database import connect
from app.seed import demo_id


class NearbyDiscoveryTests(unittest.TestCase):
    def test_nearby_search_filters_and_preserves_private_location(self):
        driver = {"id": demo_id("driver")}
        prefix = f"Nearby regression {uuid4().hex}"
        with connect() as db, db.transaction(force_rollback=True):
            def listing(name, station_type, latitude, longitude, connector="CCS2", active=True):
                station, charger = uuid4(), uuid4()
                db.execute("INSERT INTO stations (id, operator_id, availability_status) VALUES (%s, %s, %s)",
                           (station, demo_id("operator"), "active" if active else "paused"))
                db.execute("""
                    INSERT INTO station_revisions (id, station_id, name, station_type, address, public_area,
                        latitude, longitude, approval_status, is_published)
                    VALUES (%s, %s, %s, %s, 'Synthetic address', %s, %s, %s, 'approved', true)
                """, (uuid4(), station, f"{prefix} {name}", station_type, prefix, latitude, longitude))
                db.execute("INSERT INTO chargers (id, station_id) VALUES (%s, %s)", (charger, station))
                db.execute("""
                    INSERT INTO charger_revisions (id, charger_id, charger_type, connector_type, power_kw,
                        price_per_hour_paise, approval_status, is_published)
                    VALUES (%s, %s, 'DC', %s, 30, 45000, 'approved', true)
                """, (uuid4(), charger, connector))
                return station

            nearest = listing("Zulu", "authorized", 18.5, 73.8)
            private = listing("Alpha", "private", 18.545, 73.845)
            distant = listing("Beta", "authorized", 19.1, 73.8)
            incompatible = listing("Delta", "authorized", 18.51, 73.8, connector="Type 2")
            listing("Paused", "authorized", 18.5, 73.8, active=False)

            def search(**filters):
                return discover_stations(driver, db, vehicle_id=demo_id("vehicle"), place=prefix, **filters)

            all_stations = search()
            self.assertEqual([station.id for station in all_stations], [private, distant, nearest])
            self.assertTrue(all(station.distance_km is None for station in all_stations))
            origin = {"latitude": 18.5, "longitude": 73.8}
            self.assertEqual([station.id for station in search(**origin, radius_km=5)], [nearest])
            nearby = search(**origin)
            self.assertEqual([station.id for station in nearby], [nearest, private])
            self.assertAlmostEqual(nearby[0].distance_km, 0, places=6)
            self.assertGreater(nearby[1].distance_km, 5)
            self.assertEqual([station.id for station in search(**origin, radius_km=100)], [nearest, private, distant])
            self.assertEqual([station.id for station in search(**origin, compatible=False)], [nearest, incompatible, private])
            self.assertEqual([station.id for station in search(**origin, station_type="private")], [private])

            # A radius query must use exactly the coordinates shown on the public pin.
            private_pin = station_details(private, driver, db)
            self.assertEqual((private_pin.latitude, private_pin.longitude), (18.55, 73.85))
            self.assertEqual(private_pin.location, prefix)
            self.assertIsNone(private_pin.distance_km)
            public_center = search(latitude=private_pin.latitude, longitude=private_pin.longitude, radius_km=0.1)
            self.assertEqual([station.id for station in public_center], [private])
            self.assertAlmostEqual(public_center[0].distance_km, 0, places=6)
            self.assertEqual(search(latitude=18.545, longitude=73.845, radius_km=0.1), [])

            for filters in ({"latitude": 18.5}, {"longitude": 73.8}, {"radius_km": 5}):
                with self.subTest(filters=filters), self.assertRaises(HTTPException) as error:
                    search(**filters)
                self.assertEqual(error.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()
