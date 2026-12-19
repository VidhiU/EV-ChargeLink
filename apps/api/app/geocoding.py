import json
from collections import OrderedDict
from math import isfinite
from os import getenv
from threading import Lock
from time import monotonic
from typing import Annotated
from urllib.error import HTTPError
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, StringConstraints

from app.auth import Operator


router = APIRouter(tags=["station location"])
DEMO_PHOTON_URL = "https://photon.komoot.io/api/"
RESULT_LIMIT = 5
CACHE_SECONDS = 300
CACHE_LIMIT = 128
MAX_RESPONSE_BYTES = 256 * 1024


class AddressSearch(BaseModel):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]


class AddressMatch(BaseModel):
    label: str
    latitude: float
    longitude: float


_lock = Lock()
_cache: OrderedDict[tuple[str, str], tuple[float, list[AddressMatch]]] = OrderedDict()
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


def parse_matches(payload: object) -> list[AddressMatch]:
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

        street = " ".join(filter(None, (part("housenumber"), part("street"))))
        parts = (part("name"), street, part("district"), part("locality"), part("city"), part("county"),
                 part("state"), part("postcode"), part("country"))
        unique_parts = {}
        for text in filter(None, parts):
            unique_parts.setdefault(text.casefold(), text)
        label = ", ".join(unique_parts.values())
        if not label:
            continue
        match = AddressMatch(label=label, latitude=round(latitude, 6), longitude=round(longitude, 6))
        key = (match.label, match.latitude, match.longitude)
        if key not in seen:
            matches.append(match)
            seen.add(key)
        if len(matches) == RESULT_LIMIT:
            break
    return matches


def request_matches(endpoint: str, query: str) -> list[AddressMatch]:
    parts = urlsplit(endpoint)
    params = dict(parse_qsl(parts.query))
    params.update(q=query, limit=str(RESULT_LIMIT), lang="en")
    url = urlunsplit(parts._replace(query=urlencode(params)))
    request = Request(url, headers={"Accept": "application/json", "User-Agent": "ChargeLink/0.2 (operator geocoding)"})
    try:
        with urlopen(request, timeout=7) as response:
            data = response.read(MAX_RESPONSE_BYTES + 1)
        if len(data) > MAX_RESPONSE_BYTES:
            raise ValueError("Geocoder response is too large")
        return parse_matches(json.loads(data))
    except HTTPError as error:
        if error.code == 429:
            raise HTTPException(429, "Address search is busy. Try again in a moment.") from error
        raise HTTPException(503, "Address search is temporarily unavailable. Use the map or enter coordinates manually.") from error
    except (OSError, ValueError) as error:
        raise HTTPException(503, "Address search is temporarily unavailable. Use the map or enter coordinates manually.") from error


@router.post("/operator/geocode")
def search_address(payload: AddressSearch, _: Operator) -> list[AddressMatch]:
    global _next_demo_request
    endpoint = geocoder_url()
    demo = urlsplit(endpoint).hostname == "photon.komoot.io"
    if demo and getenv("APP_ENV") != "development":
        raise HTTPException(503, "Configure a geocoding server to enable address search.")
    query = " ".join(payload.query.split())
    if len(query) < 3:
        raise HTTPException(422, "Enter an address or landmark with at least three characters.")
    key = (endpoint, query.casefold())
    with _lock:
        now = monotonic()
        cached = _cache.get(key)
        if cached and cached[0] > now:
            _cache.move_to_end(key)
            return cached[1]
        if demo and now < _next_demo_request:
            raise HTTPException(429, "Address search is busy. Try again in a moment.")
        if demo:
            _next_demo_request = now + 2
    matches = request_matches(endpoint, query)
    with _lock:
        _cache[key] = (monotonic() + CACHE_SECONDS, matches)
        _cache.move_to_end(key)
        if len(_cache) > CACHE_LIMIT:
            _cache.popitem(last=False)
    return matches
