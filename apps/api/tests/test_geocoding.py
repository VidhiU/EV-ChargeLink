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
from app.geocoding import AddressMatch, AddressSearch, parse_matches, request_matches, search_address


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
