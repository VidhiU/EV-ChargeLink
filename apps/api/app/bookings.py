from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, ValidationError
from psycopg.types.json import Jsonb

from app.auth import Driver, Operator, require_development
from app.complaint_photos import ComplaintPhotoSummary, photos_by_complaint
from app.database import Connection, Db, Row
from app.events import notify
from app.listings import owned_station


router = APIRouter(tags=["bookings"])
IST = ZoneInfo("Asia/Kolkata")
HOUR = timedelta(hours=1)
OCCUPIED_STATES = ("pending_payment", "confirmed", "completed")
OPERATOR_BOOKING_PAGE_SIZE = 25
DRIVER_BOOKING_PAGE_SIZE = 25
BookingStatus = Literal["pending_payment", "expired", "confirmed", "completed", "cancelled"]
SlotStatus = Literal["available", "held", "booked", "past"]
OperatorSlotStatus = Literal[SlotStatus, "outside_operating_hours", "paused", "unavailable"]


class PublicCharger(BaseModel):
    id: UUID
    charger_type: str
    connector_type: str
    power_kw: float
    price_per_hour_paise: int


class PublicStation(BaseModel):
    id: UUID
    published_revision_id: UUID
    name: str
    station_type: str
    location: str
    latitude: float
    longitude: float
    distance_km: float | None = None
    facilities: list[str]
    chargers: list[PublicCharger]
    rating: float | None = None
    review_count: int = 0
    photo_ids: list[UUID] = Field(default_factory=list)


class SlotView(BaseModel):
    starts_at: datetime
    ends_at: datetime
    status: SlotStatus


class OperatorSlotView(BaseModel):
    starts_at: datetime
    ends_at: datetime
    status: OperatorSlotStatus


class HoldInput(BaseModel):
    charger_id: UUID
    vehicle_id: UUID
    starts_at: AwareDatetime
    request_id: UUID


class BookingView(BaseModel):
    id: UUID
    status: str
    station_name: str
    station_location: str
    charger_type: str
    connector_type: str
    power_kw: float
    vehicle: str
    vehicle_registration: str
    vehicle_battery_kwh: float | None = None
    vehicle_max_ac_kw: float | None = None
    vehicle_max_dc_kw: float | None = None
    starts_at: datetime
    ends_at: datetime
    hold_expires_at: datetime
    amount_paise: int
    payment_status: str
    latitude: float | None = None
    longitude: float | None = None
    refund_paise: int | None = None
    cancellation_reason: str | None = None
    complaint_status: str | None = None
    can_report_issue: bool = False


class DriverBookingDetail(BookingView):
    payment_reference: UUID | None
    paid_at: datetime | None
    refunded_at: datetime | None
    refund_reason: str | None


class OperatorBookingView(BookingView):
    driver_first_name: str
    driver_phone_masked: str
    operator_share_paise: int


class BookingComplaintSummary(BaseModel):
    id: UUID
    status: str
    category: str
    description: str
    filename: str | None
    photos: list[ComplaintPhotoSummary]
    created_at: datetime


class OperatorBookingDetail(OperatorBookingView):
    created_at: datetime
    paid_at: datetime
    confirmed_at: datetime
    cancelled_at: datetime | None
    settled_at: datetime | None
    commission_paise: int
    refund_at: datetime | None
    refund_reason: str | None
    complaint: BookingComplaintSummary | None


class TestPaymentInput(BaseModel):
    result: Literal["success", "decline"]
    request_id: UUID


class TestPaymentView(BaseModel):
    attempt_status: Literal["captured", "declined"]
    booking: BookingView


class BookingHistoryFilters(BaseModel):
    status: BookingStatus | None = None
    from_date: date | None = None
    to_date: date | None = None

    def validate_dates(self) -> None:
        if self.from_date and self.to_date and self.from_date > self.to_date:
            raise HTTPException(422, "The end date must be on or after the start date.")


class DriverHistoryFilters(BookingHistoryFilters):
    q: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""
    sort: Literal["newest", "oldest"] = "newest"
    cursor: str | None = Field(default=None, max_length=200)


class DriverBookingPosition(BaseModel):
    id: UUID
    starts_at: AwareDatetime
    created_at: AwareDatetime


class DriverBookingPage(BaseModel):
    bookings: list[BookingView]
    next_cursor: str | None


class OperatorHistoryFilters(BookingHistoryFilters):
    station_id: UUID | None = None
    charger_id: UUID | None = None
    payment_status: Literal["test_paid", "refunded"] | None = None
    complaint_status: Literal["none", "raised", "under_review", "rejected", "resolved", "withdrawn"] | None = None
    sort: Literal["newest", "oldest"] = "newest"


class OperatorBookingHistoryFilters(OperatorHistoryFilters):
    upcoming_cursor: str | None = Field(default=None, max_length=200)
    past_cursor: str | None = Field(default=None, max_length=200)


class OperatorBookingPosition(BaseModel):
    id: UUID
    starts_at: AwareDatetime


class OperatorBookingPage(BaseModel):
    bookings: list[OperatorBookingView]
    next_cursor: str | None


class OperatorBookingHistory(BaseModel):
    upcoming: OperatorBookingPage
    past: OperatorBookingPage


def vehicle_for(db: Connection, driver_id: UUID, vehicle_id: UUID | None = None) -> Row:
    vehicle = db.execute("""
        SELECT * FROM vehicles WHERE driver_id = %s AND archived_at IS NULL AND (%s::uuid IS NULL OR id = %s)
        ORDER BY is_default DESC, created_at, id LIMIT 1
    """, (driver_id, vehicle_id, vehicle_id)).fetchone()
    if vehicle is None:
        if vehicle_id is not None:
            raise HTTPException(404, "Vehicle not found.")
        raise HTTPException(409, "Add a vehicle to start finding chargers.")
    return vehicle


PUBLIC_CATALOG = """
    SELECT s.id AS station_id, sr.id AS published_revision_id, sr.name, sr.station_type, sr.address, sr.public_area, sr.latitude, sr.longitude,
           round(sr.latitude, CASE WHEN sr.station_type = 'private' THEN 2 ELSE 6 END) AS public_latitude,
           round(sr.longitude, CASE WHEN sr.station_type = 'private' THEN 2 ELSE 6 END) AS public_longitude,
           sr.facilities, c.id AS charger_id, cr.charger_type, cr.connector_type, cr.power_kw, cr.price_per_hour_paise,
           rv.rating, rv.review_count,
           ARRAY(SELECT p.id FROM station_gallery_photos p WHERE p.station_revision_id = sr.id ORDER BY p.slot) AS photo_ids
    FROM stations s JOIN station_revisions sr ON sr.station_id = s.id AND sr.is_published
    JOIN chargers c ON c.station_id = s.id JOIN charger_revisions cr ON cr.charger_id = c.id AND cr.is_published
    LEFT JOIN LATERAL (
        SELECT avg(rating) AS rating, count(*) AS review_count FROM station_reviews WHERE station_id = s.id AND removed_at IS NULL
    ) rv ON true
    WHERE s.archived_at IS NULL AND s.availability_status = 'active'
      AND c.archived_at IS NULL AND c.availability_status = 'active'
"""


def public_location(station: Row) -> str:
    if station["station_type"] == "private":
        return station["public_area"] or "Private location"
    return station["address"]


def catalog_result(rows) -> list[PublicStation]:
    stations = {}
    for row in rows:
        station_id = row["station_id"]
        if station_id not in stations:
            stations[station_id] = PublicStation(
                id=station_id, published_revision_id=row["published_revision_id"], name=row["name"],
                station_type=row["station_type"], location=public_location(row),
                latitude=row["public_latitude"], longitude=row["public_longitude"], distance_km=row.get("distance_km"),
                facilities=row["facilities"], chargers=[], rating=row["rating"], review_count=row["review_count"],
                photo_ids=row["photo_ids"],
            )
        stations[station_id].chargers.append(PublicCharger(
            id=row["charger_id"], charger_type=row["charger_type"], connector_type=row["connector_type"],
            power_kw=float(row["power_kw"]), price_per_hour_paise=row["price_per_hour_paise"],
        ))
    return list(stations.values())


@router.get("/driver/stations")
def discover_stations(
    driver: Driver, db: Db, vehicle_id: UUID | None = None,
    place: Annotated[str, Query(max_length=120)] = "", compatible: bool = True,
    charger_type: Literal["AC", "DC"] | None = None,
    station_type: Literal["private", "authorized"] | None = None,
    minimum_kw: Annotated[float | None, Query(ge=0)] = None,
    maximum_kw: Annotated[float | None, Query(gt=0)] = None,
    minimum_rating: Annotated[float | None, Query(ge=1, le=5)] = None,
    facility: Annotated[str | None, Query(max_length=120)] = None,
    available_today: bool = False,
    latitude: Annotated[float | None, Query(ge=-90, le=90)] = None,
    longitude: Annotated[float | None, Query(ge=-180, le=180)] = None,
    radius_km: Annotated[float | None, Query(gt=0, le=100)] = None,
    south: Annotated[float | None, Query(ge=-90, le=90)] = None,
    north: Annotated[float | None, Query(ge=-90, le=90)] = None,
    west: Annotated[float | None, Query(ge=-180, le=180)] = None,
    east: Annotated[float | None, Query(ge=-180, le=180)] = None,
) -> list[PublicStation]:
    if minimum_kw is not None and maximum_kw is not None and minimum_kw > maximum_kw:
        raise HTTPException(422, "Minimum power must be less than maximum power.")
    if (latitude is None) != (longitude is None) or (radius_km is not None and latitude is None):
        raise HTTPException(422, "Provide both latitude and longitude to search nearby.")
    has_bounds = any(value is not None for value in (south, north, west, east))
    if has_bounds and (south is None or north is None or west is None or east is None
                       or south >= north or west == east or radius_km is not None):
        raise HTTPException(422, "Provide valid place bounds without a nearby search radius.")
    vehicle = vehicle_for(db, driver["id"], vehicle_id)
    # Calculate distance from the same public coordinates that appear on the map.
    # Exact private station coordinates are only used for authorized booking details.
    rows = db.execute("WITH filtered AS (" + PUBLIC_CATALOG + """
        AND (NOT %(compatible)s OR cr.connector_type = %(connector)s)
        AND (%(charger_type)s::text IS NULL OR cr.charger_type = %(charger_type)s)
        AND (%(station_type)s::text IS NULL OR sr.station_type = %(station_type)s)
        AND (%(minimum_kw)s::numeric IS NULL OR cr.power_kw >= %(minimum_kw)s)
        AND (%(maximum_kw)s::numeric IS NULL OR cr.power_kw <= %(maximum_kw)s)
        AND (%(minimum_rating)s::numeric IS NULL OR rv.rating >= %(minimum_rating)s)
        AND (%(facility)s::text IS NULL OR sr.facilities ? %(facility)s)
        AND strpos(lower(concat_ws(' ', sr.name, sr.public_area,
                         CASE WHEN sr.station_type = 'authorized' THEN sr.address END)), lower(%(place)s)) > 0
        ), distances AS (
            SELECT *, CASE WHEN %(latitude)s::double precision IS NOT NULL THEN
                6371.0 * 2 * asin(sqrt(least(1.0,
                    power(sin(radians(public_latitude::double precision - %(latitude)s) / 2), 2)
                    + cos(radians(%(latitude)s)) * cos(radians(public_latitude::double precision))
                    * power(sin(radians(public_longitude::double precision - %(longitude)s::double precision) / 2), 2)
                ))) END AS distance_km
            FROM filtered
        )
        SELECT * FROM distances
        WHERE (NOT %(has_bounds)s OR (public_latitude BETWEEN %(south)s AND %(north)s AND (
            (%(west)s::numeric < %(east)s::numeric AND public_longitude BETWEEN %(west)s AND %(east)s)
            OR (%(west)s::numeric > %(east)s::numeric AND (public_longitude >= %(west)s OR public_longitude <= %(east)s))
        )))
          AND (%(has_bounds)s OR distance_km IS NULL OR distance_km <= %(radius_km)s)
        ORDER BY distance_km NULLS LAST, name, charger_id
    """, {
        "compatible": compatible, "connector": vehicle["connector_type"], "charger_type": charger_type,
        "station_type": station_type, "minimum_kw": minimum_kw, "maximum_kw": maximum_kw,
        "minimum_rating": minimum_rating, "facility": facility, "place": place.strip(),
        "latitude": latitude, "longitude": longitude, "radius_km": radius_km or 25,
        "has_bounds": has_bounds, "south": south, "north": north, "west": west, "east": east,
    }).fetchall()
    if available_today:
        now = datetime.now(UTC)
        slots = slots_by_charger(db, [row["charger_id"] for row in rows], now.astimezone(IST).date(), now)
        rows = [row for row in rows if any(slot.status == "available" for slot in slots[row["charger_id"]])]
    return catalog_result(rows)


@router.get("/driver/stations/{station_id}")
def station_details(station_id: UUID, driver: Driver, db: Db) -> PublicStation:
    vehicle_for(db, driver["id"])
    stations = catalog_result(db.execute(PUBLIC_CATALOG + " AND s.id = %s ORDER BY c.id", (station_id,)))
    if not stations:
        raise HTTPException(404, "Station not found.")
    return stations[0]


def check_window(day: date, now: datetime, days: int) -> None:
    today = now.astimezone(IST).date()
    if not today <= day <= today + timedelta(days=days):
        raise HTTPException(422, f"Choose today or a date within the next {days} days (IST).")


@router.get("/driver/booking-policy")
def booking_policy(_: Driver, db: Db) -> dict[str, int]:
    return db.execute("SELECT advance_days, hold_minutes FROM platform_settings WHERE id").fetchone()


def opening_slots(hours: list[Row], day: date):
    midnight = datetime.combine(day, time.min, IST)
    for hour in range(24):
        starts = midnight + hour * HOUR
        ends = starts + HOUR
        if any(
            interval["weekday"] == day.weekday()
            and datetime.combine(day, interval["opens_at"], IST) <= starts
            and ends <= (datetime.combine(day, interval["closes_at"], IST) if interval["closes_at"] is not None
                         else midnight + timedelta(days=1))
            for interval in hours
        ):
            yield starts


def slots_by_charger(db: Connection, charger_ids: list[UUID], day: date, now: datetime) -> dict[UUID, list[SlotView]]:
    if not charger_ids:
        return {}
    hours = defaultdict(list)
    for interval in db.execute("""
        SELECT * FROM charger_operating_hours WHERE charger_id = ANY(%s) AND weekday = %s
    """, (charger_ids, day.weekday())):
        hours[interval["charger_id"]].append(interval)
    day_start = datetime.combine(day, time.min, IST)
    occupied = {
        (row["charger_id"], row["starts_at"]): "held" if row["status"] == "pending_payment" else "booked"
        for row in db.execute("""
            SELECT s.charger_id, s.starts_at, b.status FROM booking_slots s JOIN bookings b ON b.slot_id = s.id
            WHERE s.charger_id = ANY(%s) AND s.starts_at >= %s AND s.starts_at < %s
              AND (b.status IN ('confirmed', 'completed') OR (b.status = 'pending_payment' AND b.hold_expires_at > %s))
        """, (charger_ids, day_start, day_start + timedelta(days=1), now))
    }
    return {
        charger_id: [
            SlotView(starts_at=starts, ends_at=starts + HOUR, status=occupied.get(
                (charger_id, starts), "past" if starts <= now else "available"
            )) for starts in sorted(set(opening_slots(hours[charger_id], day)) |
                                    {start for bay, start in occupied if bay == charger_id})
        ]
        for charger_id in charger_ids
    }


@router.get("/driver/chargers/{charger_id}/slots")
def driver_slots(charger_id: UUID, day: date, driver: Driver, db: Db) -> list[SlotView]:
    vehicle_for(db, driver["id"])
    if db.execute(PUBLIC_CATALOG + " AND c.id = %s", (charger_id,)).fetchone() is None:
        raise HTTPException(404, "Charger not found.")
    now = datetime.now(UTC)
    check_window(day, now, booking_policy(driver, db)["advance_days"])
    return slots_by_charger(db, [charger_id], day, now)[charger_id]


@router.get("/operator/stations/{station_id}/availability")
def operator_availability(station_id: UUID, day: date, operator: Operator, db: Db) -> dict[UUID, list[OperatorSlotView]]:
    station = owned_station(db, operator["id"], station_id)
    if day == date.max:
        raise HTTPException(422, "Choose an earlier date for the availability timeline.")
    chargers = db.execute("""
        SELECT c.id, c.availability_status,
               EXISTS (SELECT 1 FROM charger_revisions r WHERE r.charger_id = c.id AND r.is_published)
               AND EXISTS (SELECT 1 FROM station_revisions r WHERE r.station_id = c.station_id AND r.is_published)
               AS published
        FROM chargers c WHERE c.station_id = %s AND c.archived_at IS NULL
    """, (station_id,)).fetchall()
    slots = slots_by_charger(db, [charger["id"] for charger in chargers], day, datetime.now(UTC))
    midnight = datetime.combine(day, time.min, IST)
    hours = {midnight + hour * HOUR for hour in range(24)}
    timelines = {}
    for charger in chargers:
        states = (station["availability_status"], charger["availability_status"])
        open_status: OperatorSlotStatus = "available"
        if not charger["published"] or "suspended" in states or "closed" in states:
            open_status = "unavailable"
        elif "paused" in states:
            open_status = "paused"

        scheduled = {slot.starts_at: slot.status for slot in slots[charger["id"]]}
        outside_status: OperatorSlotStatus = "outside_operating_hours" if charger["published"] else "unavailable"
        timeline = []
        for starts in sorted(hours | scheduled.keys()):
            status = scheduled.get(starts, outside_status)
            if status == "available":
                status = open_status
            timeline.append(OperatorSlotView(starts_at=starts, ends_at=starts + HOUR, status=status))
        timelines[charger["id"]] = timeline
    return timelines


def booking_view(booking: Row, *, operator: bool = False, now: datetime | None = None) -> BookingView:
    now = now or datetime.now(UTC)
    state = booking["status"]
    if state == "pending_payment" and booking["hold_expires_at"] <= now:
        state = "expired"
    data = booking["snapshot"]
    reveal = operator or data["station_type"] == "authorized" or booking["confirmed_at"] is not None
    refund = booking.get("refund_paise")
    complaint_status = booking.get("complaint_status")
    return BookingView(
        id=booking["id"], status=state, station_name=data["station_name"],
        station_location=data["address"] if reveal else data["public_location"],
        charger_type=data["charger_type"], connector_type=data["connector_type"], power_kw=data["power_kw"],
        vehicle=data["vehicle"], vehicle_registration=data["vehicle_registration"],
        vehicle_battery_kwh=data.get("vehicle_battery_kwh"), vehicle_max_ac_kw=data.get("vehicle_max_ac_kw"),
        vehicle_max_dc_kw=data.get("vehicle_max_dc_kw"),
        starts_at=booking["starts_at"], ends_at=booking["starts_at"] + HOUR, hold_expires_at=booking["hold_expires_at"],
        amount_paise=booking["amount_paise"],
        payment_status="refunded" if refund else "test_paid" if booking["confirmed_at"] else "unpaid",
        refund_paise=refund, cancellation_reason=booking.get("cancellation_reason"),
        complaint_status=complaint_status,
        can_report_issue=(state == "confirmed" and complaint_status is None
                          and booking["starts_at"] <= now < booking["release_eligible_at"]),
        latitude=data["latitude"] if reveal else None, longitude=data["longitude"] if reveal else None,
    )


BOOKING_DETAILS = """
    SELECT b.*, s.starts_at, s.charger_id, r.amount_paise AS refund_paise,
           r.created_at AS refunded_at, r.reason AS refund_reason, co.status AS complaint_status
    FROM bookings b JOIN booking_slots s ON s.id = b.slot_id LEFT JOIN booking_refunds r ON r.booking_id = b.id
    LEFT JOIN complaints co ON co.booking_id = b.id
"""

BOOKING_DATE_FILTER = """
    AND s.starts_at >= coalesce((%s::date::timestamp AT TIME ZONE 'Asia/Kolkata'), '-infinity'::timestamptz)
    AND s.starts_at < coalesce(((%s::date + 1)::timestamp AT TIME ZONE 'Asia/Kolkata'), 'infinity'::timestamptz)
"""


@router.post("/driver/bookings", status_code=201)
def hold_slot(payload: HoldInput, driver: Driver, db: Db) -> BookingView:
    driver_id = driver["id"]
    db.execute("SELECT id FROM accounts WHERE id = %s FOR NO KEY UPDATE", (driver_id,))
    prior = db.execute(BOOKING_DETAILS + " WHERE b.driver_id = %s AND b.request_id = %s",
                       (driver_id, payload.request_id)).fetchone()
    if prior:
        if (prior["charger_id"], prior["starts_at"], prior["vehicle_id"]) != (
            payload.charger_id, payload.starts_at, payload.vehicle_id
        ):
            raise HTTPException(409, "This checkout request was already used for another slot.")
        return booking_view(prior)
    vehicle = vehicle_for(db, driver_id, payload.vehicle_id)
    db.execute("""
        SELECT s.id FROM stations s JOIN chargers c ON c.station_id = s.id WHERE c.id = %s FOR SHARE OF s, c
    """, (payload.charger_id,)).fetchone()
    listing = db.execute(PUBLIC_CATALOG + " AND c.id = %s", (payload.charger_id,)).fetchone()
    if listing is None:
        raise HTTPException(404, "Charger not found.")
    if listing["connector_type"] != vehicle["connector_type"]:
        raise HTTPException(422, "This charger is incompatible with your selected vehicle.")
    starts_at = payload.starts_at.astimezone(IST)
    now = datetime.now(UTC)
    config = db.execute("SELECT * FROM platform_settings WHERE id").fetchone()
    check_window(starts_at.date(), now, config["advance_days"])
    hours = db.execute("SELECT * FROM charger_operating_hours WHERE charger_id = %s AND weekday = %s",
                       (payload.charger_id, starts_at.weekday())).fetchall()
    if starts_at <= now or starts_at not in opening_slots(hours, starts_at.date()):
        raise HTTPException(422, "Choose a future one-hour slot within operating hours.")
    db.execute("""
        INSERT INTO booking_slots (id, charger_id, starts_at) VALUES (%s, %s, %s)
        ON CONFLICT (charger_id, starts_at) DO NOTHING
    """, (uuid4(), payload.charger_id, starts_at))
    slot = db.execute("SELECT id FROM booking_slots WHERE charger_id = %s AND starts_at = %s FOR UPDATE",
                      (payload.charger_id, starts_at)).fetchone()
    now = datetime.now(UTC)
    if starts_at <= now:
        raise HTTPException(409, "This slot has already started.")
    db.execute("""
        UPDATE bookings SET status = 'expired' WHERE slot_id = %s AND status = 'pending_payment'
        AND hold_expires_at <= %s
    """, (slot["id"], now))
    if db.execute("SELECT 1 FROM bookings WHERE slot_id = %s AND status = ANY(%s) LIMIT 1",
                  (slot["id"], list(OCCUPIED_STATES))).fetchone():
        raise HTTPException(409, "This slot is already held or booked.")
    amount = listing["price_per_hour_paise"]
    snapshot = Jsonb({
        "station_name": listing["name"], "station_type": listing["station_type"],
        "public_location": public_location(listing), "address": listing["address"],
        "latitude": float(listing["latitude"]), "longitude": float(listing["longitude"]),
        "charger_type": listing["charger_type"], "connector_type": listing["connector_type"],
        "power_kw": float(listing["power_kw"]), "vehicle": f"{vehicle['make']} {vehicle['model']}",
        "vehicle_registration": vehicle["registration_number"],
        "vehicle_battery_kwh": float(vehicle["battery_kwh"]),
        "vehicle_max_ac_kw": float(vehicle["max_ac_kw"]) if vehicle["max_ac_kw"] is not None else None,
        "vehicle_max_dc_kw": float(vehicle["max_dc_kw"]) if vehicle["max_dc_kw"] is not None else None,
    })
    booking = db.execute("""
        INSERT INTO bookings (id, slot_id, driver_id, vehicle_id, request_id, amount_paise, commission_paise,
                              hold_expires_at, release_eligible_at, snapshot)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING *
    """, (uuid4(), slot["id"], driver_id, vehicle["id"], payload.request_id, amount,
          (amount * config["commission_bps"] + 5000) // 10000,
          min(now + timedelta(minutes=config["hold_minutes"]), starts_at),
          starts_at + timedelta(hours=1 + config["escrow_hours"]), snapshot)).fetchone()
    deadline = booking["hold_expires_at"].astimezone(IST).strftime("%d %b, %I:%M %p IST")
    notify(db, driver_id, f"hold:{booking['id']}", f"Your charging slot is held until {deadline}. Complete checkout before then.",
           f"/driver/bookings/{booking['id']}")
    db.commit()
    return booking_view({**booking, "starts_at": starts_at})


def driver_booking(db: Connection, driver_id: UUID, booking_id: UUID, *, lock: bool = False) -> Row:
    query = BOOKING_DETAILS + " WHERE b.id = %s AND b.driver_id = %s"
    row = db.execute(query + (" FOR UPDATE OF b" if lock else ""), (booking_id, driver_id)).fetchone()
    if row is None:
        raise HTTPException(404, "Booking not found.")
    return row


DRIVER_BOOKING_FILTERS = BOOKING_DATE_FILTER + """
    AND (%s::text IS NULL OR CASE WHEN b.status = 'pending_payment' AND b.hold_expires_at <= %s
        THEN 'expired' ELSE b.status END = %s)
"""


def driver_history_page(db: Connection, driver_id: UUID, filters: DriverHistoryFilters) -> DriverBookingPage:
    filters.validate_dates()
    position = None
    if filters.cursor is not None:
        try:
            position = DriverBookingPosition.model_validate_json(filters.cursor)
        except ValidationError as error:
            raise HTTPException(422, "This booking history page link is invalid.") from error
    now = datetime.now(UTC)
    direction, comparison = ("DESC", "<") if filters.sort == "newest" else ("ASC", ">")
    rows = db.execute(BOOKING_DETAILS + " WHERE b.driver_id = %s" + DRIVER_BOOKING_FILTERS + f"""
        AND strpos(lower(concat_ws(' ', b.snapshot->>'station_name', b.snapshot->>'vehicle',
            b.snapshot->>'vehicle_registration', b.id::text)), lower(%s)) > 0
        AND (%s::timestamptz IS NULL OR (s.starts_at, b.created_at, b.id) {comparison} (%s, %s, %s))
        ORDER BY s.starts_at {direction}, b.created_at {direction}, b.id {direction} LIMIT %s
    """, (driver_id, filters.from_date, filters.to_date, filters.status, now, filters.status, filters.q,
          position.starts_at if position else None, position.starts_at if position else None,
          position.created_at if position else None, position.id if position else None,
          DRIVER_BOOKING_PAGE_SIZE + 1)).fetchall()
    visible = rows[:DRIVER_BOOKING_PAGE_SIZE]
    next_cursor = (DriverBookingPosition.model_validate(visible[-1]).model_dump_json()
                   if len(rows) > DRIVER_BOOKING_PAGE_SIZE else None)
    return DriverBookingPage(bookings=[booking_view(row, now=now) for row in visible], next_cursor=next_cursor)


@router.get("/driver/bookings/history")
def driver_booking_history(driver: Driver, db: Db, filters: Annotated[DriverHistoryFilters, Query()]) -> DriverBookingPage:
    return driver_history_page(db, driver["id"], filters)


@router.get("/driver/bookings/{booking_id}")
def get_booking(booking_id: UUID, driver: Driver, db: Db) -> DriverBookingDetail:
    booking = driver_booking(db, driver["id"], booking_id)
    payment = None
    if booking["confirmed_at"] is not None:
        payment = db.execute("""
            SELECT p.id, p.created_at FROM payment_attempts p JOIN bookings b ON b.id = p.booking_id
            WHERE b.id = %s AND b.driver_id = %s AND p.status = 'captured'
        """, (booking_id, driver["id"])).fetchone()
    return DriverBookingDetail(
        **booking_view(booking).model_dump(), payment_reference=payment["id"] if payment else None,
        paid_at=payment["created_at"] if payment else booking["confirmed_at"],
        refunded_at=booking["refunded_at"], refund_reason=booking["refund_reason"],
    )


@router.get("/driver/bookings")
def get_driver_bookings(driver: Driver, db: Db, filters: Annotated[BookingHistoryFilters, Query()]) -> list[BookingView]:
    filters.validate_dates()
    now = datetime.now(UTC)
    rows = db.execute(BOOKING_DETAILS + " WHERE b.driver_id = %s" + DRIVER_BOOKING_FILTERS + """
        ORDER BY s.starts_at DESC, b.created_at DESC, b.id DESC LIMIT 100
    """, (driver["id"], filters.from_date, filters.to_date, filters.status, now, filters.status))
    return [booking_view(row, now=now) for row in rows]


@router.post("/driver/bookings/{booking_id}/test-payment")
def pay_booking(booking_id: UUID, payload: TestPaymentInput, driver: Driver, db: Db) -> TestPaymentView:
    require_development()
    booking = driver_booking(db, driver["id"], booking_id, lock=True)
    attempt = db.execute("SELECT status FROM payment_attempts WHERE booking_id = %s AND request_id = %s",
                         (booking_id, payload.request_id)).fetchone()
    if attempt is not None:
        return TestPaymentView(attempt_status=attempt["status"], booking=booking_view(booking))
    if booking["confirmed_at"] is not None:
        return TestPaymentView(attempt_status="captured", booking=booking_view(booking))
    now = datetime.now(UTC)
    if booking["status"] != "pending_payment" or booking["hold_expires_at"] <= now:
        if booking["status"] == "pending_payment":
            db.execute("UPDATE bookings SET status = 'expired' WHERE id = %s", (booking_id,))
            db.commit()
        raise HTTPException(409, "The hold has expired. Choose another available slot.")
    status = "captured" if payload.result == "success" else "declined"
    db.execute("""
        INSERT INTO payment_attempts (id, booking_id, request_id, status, amount_paise)
        VALUES (%s, %s, %s, %s, %s)
    """, (uuid4(), booking_id, payload.request_id, status, booking["amount_paise"]))
    if status == "captured":
        db.execute("UPDATE bookings SET status = 'confirmed', confirmed_at = %s WHERE id = %s", (now, booking_id))
        booking.update(status="confirmed", confirmed_at=now)
        operator = db.execute("""
            SELECT s.operator_id FROM chargers c JOIN stations s ON s.id = c.station_id WHERE c.id = %s
        """, (booking["charger_id"],)).fetchone()
        notify(db, driver["id"], f"confirmed:{booking_id}", "Your charging reservation is confirmed.",
               f"/driver/bookings/{booking_id}")
        notify(db, operator["operator_id"], f"confirmed:{booking_id}", "A driver confirmed a new reservation.", "/operator/bookings")
    db.commit()
    return TestPaymentView(attempt_status=status, booking=booking_view(booking))


OPERATOR_BOOKING_COLUMNS = """
    b.*, s.starts_at, a.display_name, a.phone, r.amount_paise AS refund_paise, co.status AS complaint_status
"""
OPERATOR_BOOKING_FROM = """
        FROM bookings b JOIN booking_slots s ON s.id = b.slot_id LEFT JOIN booking_refunds r ON r.booking_id = b.id
        JOIN chargers c ON c.id = s.charger_id JOIN stations t ON t.id = c.station_id
        JOIN accounts a ON a.id = b.driver_id
        LEFT JOIN complaints co ON co.booking_id = b.id
        WHERE t.operator_id = %s AND b.confirmed_at IS NOT NULL
"""

OPERATOR_BOOKING_FILTERS = """
    AND t.id = coalesce(%s, t.id) AND c.id = coalesce(%s, c.id)
    AND b.status = coalesce(%s, b.status)
    AND (%s::text IS NULL OR coalesce(co.status, 'none') = %s)
    AND (%s::text IS NULL OR CASE WHEN r.booking_id IS NULL THEN 'test_paid' ELSE 'refunded' END = %s)
""" + BOOKING_DATE_FILTER


def operator_booking_view(row: Row) -> OperatorBookingView:
    return OperatorBookingView(
        **booking_view(row, operator=True).model_dump(),
        driver_first_name=(row["display_name"].split() or ["Driver"])[0],
        driver_phone_masked=f"•••• {row['phone'][-4:]}" if row["phone"] else "—",
        operator_share_paise=row["amount_paise"] - row["commission_paise"],
    )


@router.get("/operator/bookings")
def get_operator_bookings(operator: Operator, db: Db, filters: Annotated[OperatorHistoryFilters, Query()]) -> list[OperatorBookingView]:
    filters.validate_dates()
    direction = "ASC" if filters.sort == "oldest" else "DESC"
    rows = db.execute("SELECT " + OPERATOR_BOOKING_COLUMNS + OPERATOR_BOOKING_FROM + OPERATOR_BOOKING_FILTERS +
                      f" ORDER BY s.starts_at {direction}, b.id {direction} LIMIT 100",
                      operator_history_params(operator["id"], filters))
    return [operator_booking_view(row) for row in rows]


def operator_history_params(operator_id: UUID, filters: OperatorHistoryFilters) -> tuple:
    return (operator_id, filters.station_id, filters.charger_id, filters.status,
        filters.complaint_status, filters.complaint_status, filters.payment_status, filters.payment_status,
        filters.from_date, filters.to_date,
    )


def operator_position_params(cursor: str | None) -> tuple:
    if cursor is None:
        return None, None, None
    try:
        position = OperatorBookingPosition.model_validate_json(cursor)
    except ValidationError as error:
        raise HTTPException(422, "This session history page link is invalid.") from error
    return position.starts_at, position.starts_at, position.id


def operator_booking_page(rows: list[Row], *, newest_first: bool = False) -> OperatorBookingPage:
    rows.sort(key=lambda row: (row["starts_at"], row["id"]), reverse=newest_first)
    visible = rows[:OPERATOR_BOOKING_PAGE_SIZE]
    cursor = (OperatorBookingPosition.model_validate(visible[-1]).model_dump_json()
              if len(rows) > OPERATOR_BOOKING_PAGE_SIZE else None)
    return OperatorBookingPage(bookings=[operator_booking_view(row) for row in visible], next_cursor=cursor)


@router.get("/operator/bookings/history")
def operator_booking_history(operator: Operator, db: Db,
                             filters: Annotated[OperatorBookingHistoryFilters, Query()]) -> OperatorBookingHistory:
    filters.validate_dates()
    newest_first = filters.sort == "newest"
    direction, comparison = ("DESC", "<") if newest_first else ("ASC", ">")
    limit = OPERATOR_BOOKING_PAGE_SIZE + 1
    rows = db.execute("WITH matching_bookings AS NOT MATERIALIZED (SELECT " + OPERATOR_BOOKING_COLUMNS + """,
        b.status = 'confirmed' AND s.starts_at > %s AS upcoming
    """ + OPERATOR_BOOKING_FROM + OPERATOR_BOOKING_FILTERS + f"""
    )
    (SELECT * FROM matching_bookings WHERE upcoming
        AND (%s::timestamptz IS NULL OR (starts_at, id) > (%s, %s))
        ORDER BY starts_at, id LIMIT %s)
    UNION ALL
    (SELECT * FROM matching_bookings WHERE NOT upcoming
        AND (%s::timestamptz IS NULL OR (starts_at, id) {comparison} (%s, %s))
        ORDER BY starts_at {direction}, id {direction} LIMIT %s)
    """, (datetime.now(UTC) - HOUR, *operator_history_params(operator["id"], filters),
          *operator_position_params(filters.upcoming_cursor), limit, *operator_position_params(filters.past_cursor), limit)).fetchall()
    return OperatorBookingHistory(
        upcoming=operator_booking_page([row for row in rows if row["upcoming"]]),
        past=operator_booking_page([row for row in rows if not row["upcoming"]], newest_first=newest_first),
    )


@router.get("/operator/bookings/{booking_id}")
def get_operator_booking(booking_id: UUID, operator: Operator, db: Db) -> OperatorBookingDetail:
    row = db.execute("SELECT " + OPERATOR_BOOKING_COLUMNS + """,
        r.created_at AS refund_at, r.reason AS refund_reason,
        co.id AS complaint_id, co.category, co.description, co.created_at AS complaint_created_at,
        coalesce((SELECT p.created_at FROM payment_attempts p
                  WHERE p.booking_id = b.id AND p.status = 'captured'), b.confirmed_at) AS paid_at
    """ + OPERATOR_BOOKING_FROM + " AND b.id = %s", (operator["id"], booking_id)).fetchone()
    if row is None:
        raise HTTPException(404, "Booking not found.")
    complaint = None
    if row["complaint_id"] is not None:
        photos = photos_by_complaint(db, [row["complaint_id"]]).get(row["complaint_id"], [])
        complaint = BookingComplaintSummary(
            id=row["complaint_id"], status=row["complaint_status"], category=row["category"],
            description=row["description"], filename=photos[0].filename if photos else None, photos=photos,
            created_at=row["complaint_created_at"],
        )
    return OperatorBookingDetail(
        **operator_booking_view(row).model_dump(), created_at=row["created_at"], paid_at=row["paid_at"],
        confirmed_at=row["confirmed_at"], cancelled_at=row["cancelled_at"], settled_at=row["settled_at"],
        commission_paise=row["commission_paise"], refund_at=row["refund_at"], refund_reason=row["refund_reason"],
        complaint=complaint,
    )


def expire_holds(db: Connection) -> None:
    rows = db.execute("""
        UPDATE bookings SET status = 'expired' WHERE status = 'pending_payment' AND hold_expires_at <= now()
        RETURNING id, driver_id
    """).fetchall()
    for row in rows:
        notify(db, row["driver_id"], f"expired:{row['id']}", "Your unpaid reservation has expired.",
               f"/driver/bookings/{row['id']}")
