import io
import json
import os
import unittest
from collections import OrderedDict
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from fastapi import HTTPException

from app import geocoding
from app.geocoding import AddressMatch, AddressSearch, PlaceBounds, parse_matches, request_matches, search_address, search_places


def feature(name="Sample Building", coordinates=None):
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": coordinates if coordinates is not None else [73.8155128, 18.5052224]},
        "properties": {"name": name, "street": "Sample Road", "housenumber": "42", "city": "Pune", "country": "India"},
    }


class GeocodingTests(unittest.TestCase):
    def test_geojson_coordinate_order_and_precision(self):
        results = parse_matches({"features": [feature(), feature(), feature("Invalid", [180, 91]),
                                              feature("Not finite", [float("nan"), 18]), feature("Empty", [])]})
        self.assertEqual(results, [AddressMatch(label="Sample Building, 42 Sample Road, Pune, India",
                                               latitude=18.505222, longitude=73.815513)])
        self.assertEqual(parse_matches({"features": []}), [])
        with self.assertRaises(ValueError):
            parse_matches({"error": "invalid response"})

    def test_request_encoding_and_result_limit(self):
        features = [feature(f"Building {index}") for index in range(8)]
        with patch("app.geocoding.urlopen", return_value=io.BytesIO(json.dumps({"features": features}).encode())) as opened:
            results = request_matches("https://example.test/api/", "Sample Road, Pune & nearby")
        self.assertEqual(len(results), 5)
        request = opened.call_args.args[0]
        self.assertEqual(parse_qs(urlsplit(request.full_url).query)["q"], ["Sample Road, Pune & nearby"])
        self.assertEqual(parse_qs(urlsplit(request.full_url).query)["limit"], ["5"])
        self.assertEqual(opened.call_args.kwargs["timeout"], 7)

    def test_geographic_search_returns_indian_areas_and_landmarks(self):
        locality = feature("Kothrud", [73.8056676, 18.5072618])
        locality["properties"] = {"name": "Kothrud", "type": "locality", "city": "Pune", "country": "India",
                                  "extent": [73.78413, 18.522395, 73.8274981, 18.4920458]}
        street = feature("Kothrud Road")
        street["properties"].update(type="street", district="Kothrud", city="Anandnagar", countrycode="IN")
        foreign = feature("Other city", [0, 50])
        foreign["properties"].update(type="city", country="United Kingdom", countrycode="GB")
        with patch("app.geocoding.urlopen", return_value=io.BytesIO(json.dumps({"features": [street, foreign, locality]}).encode())) as opened:
            matches = request_matches("https://example.test/api/", "Kothrud", geographic=True)
        self.assertEqual(parse_qs(urlsplit(opened.call_args.args[0].full_url).query)["countrycode"], ["IN"])
        self.assertEqual(len(matches), 2)
        with patch.object(geocoding, "lookup_address", return_value=matches) as lookup:
            places = search_places(AddressSearch(query="Kothrud"), {})
        lookup.assert_called_once_with("Kothrud", geographic=True)
        self.assertEqual(len(places), 3)
        place = places[0]
        self.assertEqual(place.label, "Kothrud, Pune, India")
        self.assertEqual(place.bounds, PlaceBounds(west=73.78413, south=18.4920458, east=73.8274981, north=18.522395))
        self.assertFalse(place.approximate)
        self.assertTrue(places[1].approximate)
        self.assertTrue(places[2].landmark)

    def test_landmark_queries_suggest_their_neighbourhood(self):
        camp = feature("Sample landmark in Pune Camp", [73.8857, 18.5126])
        camp["properties"] = {"name": "Sample landmark in Pune Camp", "type": "house", "district": "Pune Cantonment",
                              "city": "Pune", "state": "Maharashtra", "country": "India", "countrycode": "IN",
                              "extent": [73.8856, 18.5127, 73.8858, 18.5125]}
        matches = parse_matches({"features": [camp]}, geographic=True)
        with patch.object(geocoding, "lookup_address", return_value=matches):
            places = search_places(AddressSearch(query="Camp Pune"), {})
        self.assertEqual(places[0].label, "Pune Cantonment, Pune, Maharashtra, India")
        self.assertTrue(places[0].approximate)
        self.assertFalse(places[0].landmark)
        self.assertGreater(places[0].bounds.north - places[0].bounds.south, 0.05)
        self.assertTrue(places[1].landmark)

    def test_point_only_and_invalid_extent_fallback(self):
        city = feature("Sample City", [72.87, 19.05])
        city["properties"] = {"name": "Sample City", "type": "city", "country": "India", "extent": [72, 18, 73, 19]}
        matches = parse_matches({"features": [city]}, geographic=True)
        self.assertIsNone(matches[0].bounds)
        with patch.object(geocoding, "lookup_address", return_value=matches):
            place = search_places(AddressSearch(query="Sample City"), {})[0]
        self.assertTrue(place.approximate)
        self.assertLess(place.bounds.south, 19.05 - 0.2)
        self.assertGreater(place.bounds.north, 19.05 + 0.2)
        with patch.object(geocoding, "lookup_address", return_value=[]):
            self.assertEqual(search_places(AddressSearch(query="Unknown Place"), {}), [])

    def test_cache_and_demo_request_limit(self):
        match = AddressMatch(label="Sample", latitude=18.5, longitude=73.8)
        with patch.dict(os.environ, {"APP_ENV": "development", "GEOCODER_URL": ""}), \
                patch.object(geocoding, "_cache", OrderedDict()), patch.object(geocoding, "_next_demo_request", 0), \
                patch.object(geocoding, "monotonic", return_value=100) as clock, \
                patch.object(geocoding, "request_matches", return_value=[match]) as lookup:
            self.assertEqual(search_address(AddressSearch(query="Sample Road"), {}), [match])
            self.assertEqual(search_address(AddressSearch(query="sample  road"), {}), [match])
            self.assertEqual(lookup.call_count, 1)
            with self.assertRaises(HTTPException) as error:
                search_address(AddressSearch(query="New Address"), {})
            self.assertEqual(error.exception.status_code, 429)
            clock.return_value = 103
            self.assertEqual(search_address(AddressSearch(query="New Address"), {}), [match])
            self.assertEqual(lookup.call_count, 2)

    def test_driver_place_search_waits_for_next_demo_window(self):
        match = AddressMatch(label="Sample City", latitude=18.5, longitude=73.8, feature_type="city")
        with patch.dict(os.environ, {"APP_ENV": "development", "GEOCODER_URL": ""}), \
                patch.object(geocoding, "_cache", OrderedDict()), patch.object(geocoding, "_next_demo_request", 102), \
                patch.object(geocoding, "monotonic", return_value=100) as clock, \
                patch.object(geocoding, "sleep", side_effect=lambda _: setattr(clock, "return_value", 102)) as wait, \
                patch.object(geocoding, "request_matches", return_value=[match]) as lookup:
            self.assertEqual(search_places(AddressSearch(query="Sample City"), {})[0].label, "Sample City")
            self.assertEqual(search_places(AddressSearch(query="Sample City"), {})[0].label, "Sample City")
            wait.assert_called_once_with(2)
            lookup.assert_called_once()

    def test_provider_errors_and_production_configuration(self):
        errors = [(TimeoutError(), 503), (HTTPError("https://example.test/api", 429, "limited", {}, None), 429)]
        for upstream_error, status in errors:
            with self.subTest(status=status), patch("app.geocoding.urlopen", side_effect=upstream_error):
                with self.assertRaises(HTTPException) as error:
                    request_matches("https://example.test/api/", "Sample Road")
                self.assertEqual(error.exception.status_code, status)
        for endpoint in ("", geocoding.DEMO_PHOTON_URL, "not-a-url"):
            with self.subTest(endpoint=endpoint), patch.dict(os.environ, {"APP_ENV": "production", "GEOCODER_URL": endpoint}):
                with self.assertRaises(HTTPException) as error:
                    search_address(AddressSearch(query="Sample Road"), {})
                self.assertEqual(error.exception.status_code, 503)


if __name__ == "__main__":
    unittest.main()
