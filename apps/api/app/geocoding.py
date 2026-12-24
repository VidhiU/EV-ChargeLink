import json
from collections import OrderedDict
from math import cos, isfinite, radians
from os import getenv
from threading import Lock
from time import monotonic, sleep
from typing import Annotated
from urllib.error import HTTPError
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, StringConstraints

from app.auth import Driver, Operator


router = APIRouter(tags=["station location"])
DEMO_PHOTON_URL = "https://photon.komoot.io/api/"
RESULT_LIMIT = 5
PLACE_LOOKUP_LIMIT = 10
AREA_TYPES = {"city", "county", "district", "locality", "suburb", "town", "village", "hamlet", "neighbourhood"}
CACHE_SECONDS = 300
CACHE_LIMIT = 128
MAX_RESPONSE_BYTES = 256 * 1024


class AddressSearch(BaseModel):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]


class PlaceBounds(BaseModel):
    west: float
    south: float
    east: float
    north: float


class AddressMatch(BaseModel):
    label: str
    latitude: float
    longitude: float
    feature_type: str | None = None
    bounds: PlaceBounds | None = None
    area_label: str | None = None


class PlaceMatch(BaseModel):
    label: str
    latitude: float
    longitude: float
    bounds: PlaceBounds
    approximate: bool
    landmark: bool = False


_lock = Lock()
_cache: OrderedDict[tuple[str, str, bool], tuple[float, list[AddressMatch]]] = OrderedDict()
_next_demo_request = 0.0


def geocoder_url() -> str:
    configured = getenv("GEOCODER_URL", "").strip()
    if configured:
        try:
            parts = urlsplit(configured)
            if parts.scheme in ("http", "https") and parts.hostname:
                return configured
        except ValueError:
            pass
        raise HTTPException(503, "The address search server is unavailable. Place the map pin manually.")
    if getenv("APP_ENV") == "development":
        return DEMO_PHOTON_URL
    raise HTTPException(503, "Address search is unavailable. Place the map pin or enter coordinates manually.")


def parse_extent(extent: object, latitude: float, longitude: float) -> PlaceBounds | None:
    if not isinstance(extent, list) or len(extent) != 4 or any(
        isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value)
        for value in extent
    ):
        return None
    # Photon supplies the upper-left and lower-right corners of its extent.
    west, north, east, south = extent
    if not (-180 <= west <= 180 and -180 <= east <= 180 and -90 <= south < north <= 90 and west != east):
        return None
    inside_longitude = west <= longitude <= east if west < east else longitude >= west or longitude <= east
    if not (south <= latitude <= north and inside_longitude):
        return None
    return PlaceBounds(west=west, south=south, east=east, north=north)


def approximate_bounds(match: AddressMatch) -> PlaceBounds:
    # Point-only city and locality records have no extent. Use a search area sized for the place type.
    radius_km = {"city": 25, "town": 10, "county": 50, "district": 5, "suburb": 4,
                 "locality": 4, "village": 4, "hamlet": 2, "neighbourhood": 3}.get(match.feature_type, 4)
    latitude_delta = radius_km / 111.2
    south = max(-90.0, match.latitude - latitude_delta)
    north = min(90.0, match.latitude + latitude_delta)
    if south == -90 or north == 90:
        return PlaceBounds(west=-180, south=south, east=180, north=north)
    longitude_delta = min(180.0, latitude_delta / max(0.000001, cos(radians(match.latitude))))
    if longitude_delta == 180:
        return PlaceBounds(west=-180, south=south, east=180, north=north)
    west = (match.longitude - longitude_delta + 180) % 360 - 180
    east = (match.longitude + longitude_delta + 180) % 360 - 180
    return PlaceBounds(west=west, south=south, east=east, north=north)


def distinct_label(parts: tuple[str, ...]) -> str:
    unique_parts = {}
    for part in filter(None, parts):
        unique_parts.setdefault(part.casefold(), part)
    return ", ".join(unique_parts.values())


def parse_matches(payload: object, *, geographic: bool = False) -> list[AddressMatch]:
    if not isinstance(payload, dict) or not isinstance(payload.get("features"), list):
        raise ValueError("Invalid geocoder response")
    matches = []
    seen = set()
    for feature in payload["features"]:
        if not isinstance(feature, dict):
            continue
        geometry = feature.get("geometry")
        properties = feature.get("properties")
        if not isinstance(geometry, dict) or not isinstance(properties, dict) or geometry.get("type") != "Point":
            continue
        coordinates = geometry.get("coordinates")
        if not isinstance(coordinates, list) or len(coordinates) < 2:
            continue
        longitude, latitude = coordinates[:2]
        if isinstance(latitude, bool) or isinstance(longitude, bool) or not isinstance(latitude, (int, float)) or not isinstance(longitude, (int, float)):
            continue
        if abs(latitude) > 90 or abs(longitude) > 180 or not isfinite(latitude) or not isfinite(longitude):
            continue
        def part(key: str) -> str:
            value = properties.get(key)
            return value.strip() if isinstance(value, str) else ""

        if geographic and (part("countrycode").upper() or ("IN" if part("country").casefold() == "india" else "")) != "IN":
            continue
        street = " ".join(filter(None, (part("housenumber"), part("street"))))
        parts = (part("name"), street, part("district"), part("locality"), part("city"), part("county"),
                 part("state"), part("postcode"), part("country"))
        label = distinct_label(parts)
        if not label:
            continue
        feature_type = part("type") or part("osm_value") or None
        area_name = part("name") if feature_type in AREA_TYPES else part("locality") or part("district")
        area_label = distinct_label((area_name, part("city"), part("state"), part("country"))) if area_name else None
        match = AddressMatch(label=label, latitude=round(latitude, 6), longitude=round(longitude, 6),
                             feature_type=feature_type, bounds=parse_extent(properties.get("extent"), latitude, longitude),
                             area_label=area_label if geographic else None)
        key = (match.label, match.latitude, match.longitude)
        if key not in seen:
            matches.append(match)
            seen.add(key)
        if len(matches) == (PLACE_LOOKUP_LIMIT if geographic else RESULT_LIMIT):
            break
    return matches


def request_matches(endpoint: str, query: str, *, geographic: bool = False) -> list[AddressMatch]:
    parts = urlsplit(endpoint)
    params = dict(parse_qsl(parts.query))
    params.update(q=query, limit=str(PLACE_LOOKUP_LIMIT if geographic else RESULT_LIMIT), lang="en")
    if geographic:
        params["countrycode"] = "IN"
    url = urlunsplit(parts._replace(query=urlencode(params, doseq=True)))
    request = Request(url, headers={"Accept": "application/json", "User-Agent": "ChargeLink/0.2 (geocoding)"})
    try:
        with urlopen(request, timeout=7) as response:
            data = response.read(MAX_RESPONSE_BYTES + 1)
        if len(data) > MAX_RESPONSE_BYTES:
            raise ValueError("Geocoder response is too large")
        return parse_matches(json.loads(data), geographic=geographic)
    except HTTPError as error:
        if error.code == 429:
            raise HTTPException(429, "Address search is busy. Try again in a moment.") from error
        raise HTTPException(503, "Address search is temporarily unavailable. Use the map or enter coordinates manually.") from error
    except (OSError, ValueError) as error:
        raise HTTPException(503, "Address search is temporarily unavailable. Use the map or enter coordinates manually.") from error


def lookup_address(query: str, *, geographic: bool = False) -> list[AddressMatch]:
    global _next_demo_request
    endpoint = geocoder_url()
    demo = urlsplit(endpoint).hostname == "photon.komoot.io"
    if demo and getenv("APP_ENV") != "development":
        raise HTTPException(503, "Configure a geocoding server to enable address search.")
    query = " ".join(query.split())
    if len(query) < 3:
        raise HTTPException(422, "Enter an address or landmark with at least three characters.")
    key = (endpoint, query.casefold(), geographic)
    for attempt in range(2):
        with _lock:
            now = monotonic()
            cached = _cache.get(key)
            if cached and cached[0] > now:
                _cache.move_to_end(key)
                return cached[1]
            wait_seconds = max(0.0, _next_demo_request - now) if demo else 0.0
            if wait_seconds == 0:
                if demo:
                    _next_demo_request = now + 2
                break
        if not geographic or attempt == 1:
            raise HTTPException(429, "Address search is busy. Try again in a moment.")
        # A driver changing city immediately can wait for the next local demo request window.
        sleep(wait_seconds)
    matches = request_matches(endpoint, query, geographic=geographic)
    with _lock:
        _cache[key] = (monotonic() + CACHE_SECONDS, matches)
        _cache.move_to_end(key)
        if len(_cache) > CACHE_LIMIT:
            _cache.popitem(last=False)
    return matches


@router.post("/operator/geocode")
def search_address(payload: AddressSearch, _: Operator) -> list[AddressMatch]:
    return lookup_address(payload.query)


@router.post("/driver/geocode")
def search_places(payload: AddressSearch, _: Driver) -> list[PlaceMatch]:
    matches = lookup_address(payload.query, geographic=True)
    geographic_areas = {match.area_label.casefold(): match for match in reversed(matches)
                        if match.feature_type in AREA_TYPES and match.area_label}
    areas: dict[str, PlaceMatch] = {}
    landmarks: list[PlaceMatch] = []
    for match in matches:
        if match.feature_type in AREA_TYPES:
            key = (match.area_label or match.label).casefold()
            area = geographic_areas.get(key, match)
            areas.setdefault(key, PlaceMatch(label=area.label, latitude=area.latitude, longitude=area.longitude,
                                            bounds=area.bounds or approximate_bounds(area), approximate=area.bounds is None))
            continue
        if match.area_label:
            key = match.area_label.casefold()
            if key not in areas:
                # A landmark can identify a neighbourhood even when its name is an alias in the map data.
                area = geographic_areas.get(key) or AddressMatch(label=match.area_label, latitude=match.latitude,
                                                                longitude=match.longitude, feature_type="locality")
                areas[key] = PlaceMatch(label=area.label, latitude=area.latitude, longitude=area.longitude,
                                        bounds=area.bounds or approximate_bounds(area), approximate=area.bounds is None)
        landmarks.append(PlaceMatch(label=match.label, latitude=match.latitude, longitude=match.longitude,
                                    bounds=approximate_bounds(match), approximate=True, landmark=True))
    query_words = payload.query.casefold().replace(",", " ").split()
    query_text = " ".join(query_words)

    def exact_area_rank(area: PlaceMatch) -> bool:
        label = area.label.casefold()
        name = label.split(",", 1)[0]
        # Prefer an actual extent for the named place over approximate neighbourhoods
        # derived from its streets, but keep provider order for landmark aliases.
        return not (not area.approximate and name in query_text and all(word in label for word in query_words))

    ordered_areas = sorted(areas.values(), key=exact_area_rank)
    return [*ordered_areas, *landmarks][:RESULT_LIMIT]
