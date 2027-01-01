import re
from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, ValidationError
from psycopg.errors import UniqueViolation

from app.auth import Admin, CurrentAccount, Driver, Operator
from app.bookings import BOOKING_DETAILS, PUBLIC_CATALOG, DriverBookingPage, DriverHistoryFilters, driver_history_page
from app.database import Connection, Db
from app.evidence import operator_documents, queue_current_operator_reviews
from app.listings import Name, VehicleInput, owned_station
from app.operations import ComplaintHistoryFilters, ComplaintRecord, complaint_records
from app.schemas import OPERATOR_PHONE_PATTERN, OperatorProfile, PayoutDestination, Phone, VehicleSummary

router = APIRouter(tags=["accounts and engagement"])
PaymentActivityKind = Literal["payment", "declined", "refund"]
PAYMENT_PAGE_SIZE = 25
OperatorType = Literal["authorized", "private"]
AccountStatus = Literal["active", "disabled"]
ListingVerification = Literal["approved", "awaiting_review", "revoked", "rejected", "not_submitted"]


class StationReviewInput(BaseModel):
    rating: int = Field(ge=1, le=5)
    content: Annotated[str, StringConstraints(strip_whitespace=True, max_length=600)] = ""


class StationReview(BaseModel):
    booking_id: UUID
    station_id: UUID
    station_name: str
    rating: int
    content: str | None
    reviewer: str
    created_at: datetime


class OperatorStationReviews(BaseModel):
    average_rating: float | None
    review_count: int
    reviews: list[StationReview]


class PaymentHistoryFilters(BaseModel):
    kind: PaymentActivityKind | None = None
    from_date: date | None = None
    to_date: date | None = None
    cursor: str | None = Field(default=None, max_length=200)


class PaymentActivityPosition(BaseModel):
    id: UUID
    kind: PaymentActivityKind
    occurred_at: AwareDatetime


class PaymentActivityEntry(PaymentActivityPosition):
    booking_id: UUID
    station_name: str
    amount_paise: int
    payment_reference: UUID | None
    gateway_reference: str | None = None
    payment_provider: str | None = None
    refund_status: str | None = None


class PaymentActivityPage(BaseModel):
    entries: list[PaymentActivityEntry]
    older_cursor: str | None


class DriverAccountHistory(BaseModel):
    bookings: DriverBookingPage
    payments: PaymentActivityPage
    complaints: list[ComplaintRecord]
    next_complaint_offset: int | None


class AccountDirectoryEntry(BaseModel):
    id: UUID
    display_name: str
    email: str | None
    email_verified_at: datetime | None
    phone: str | None
    created_at: datetime
    disabled_at: datetime | None
    company: str | None
    operator_type: OperatorType | None
    station_count: int
    account_status: AccountStatus
    verification_status: ListingVerification | None
    vehicle_count: int
    booking_count: int


class OperatorProfileInput(BaseModel):
    display_name: Name
    company: Name
    phone: Phone | None = None
    payout_destination: PayoutDestination


@router.get("/operator/profile")
def get_operator_profile(operator: Operator, db: Db) -> OperatorProfile:
    row = db.execute("""
        SELECT a.display_name, a.phone, a.email, o.name AS company, o.operator_type, o.payout_destination,
            (SELECT count(*) FROM stations s WHERE s.operator_id = a.id AND s.archived_at IS NULL
                AND s.availability_status = 'active' AND EXISTS (
                    SELECT 1 FROM station_revisions r WHERE r.station_id = s.id AND r.is_published)) AS active_station_count,
            (SELECT count(*) FROM chargers c JOIN stations s ON s.id = c.station_id WHERE s.operator_id = a.id
                AND c.archived_at IS NULL AND s.archived_at IS NULL AND EXISTS (
                    SELECT 1 FROM charger_revisions r WHERE r.charger_id = c.id AND r.is_published)) AS approved_charger_count,
            (SELECT avg(r.rating) FROM station_reviews r JOIN stations s ON s.id = r.station_id
                WHERE s.operator_id = a.id AND r.removed_at IS NULL) AS average_rating
        FROM accounts a JOIN operator_profiles o ON o.account_id = a.id WHERE a.id = %s
    """, (operator["id"],)).fetchone()
    if row is None:
        raise HTTPException(404, "Operator profile not found.")
    return OperatorProfile.model_validate(row)


@router.patch("/operator/profile", status_code=204)
def update_operator_profile(payload: OperatorProfileInput, operator: Operator, db: Db) -> None:
    if (operator["demo_only"] and payload.phone
            and not re.fullmatch(OPERATOR_PHONE_PATTERN, payload.phone)):
        raise HTTPException(422, "Use +919000001 followed by three digits for this operator account.")
    try:
        db.execute("UPDATE accounts SET display_name = %s, phone = %s WHERE id = %s",
                   (payload.display_name, payload.phone, operator["id"]))
    except UniqueViolation as exc:
        raise HTTPException(409, "That phone number is already associated with an account.") from exc
    profile = db.execute("""
        UPDATE operator_profiles SET name = %s, payout_destination = %s WHERE account_id = %s RETURNING account_id
    """, (payload.company, payload.payout_destination, operator["id"])).fetchone()
    if profile is None:
        raise HTTPException(404, "Operator profile not found.")
    queue_current_operator_reviews(db, operator["id"])
    db.commit()


@router.patch("/driver/vehicles/{vehicle_id}")
def edit_vehicle(vehicle_id: UUID, payload: VehicleInput, driver: Driver, db: Db) -> VehicleSummary:
    owner = driver["id"]
    db.execute("SELECT 1 FROM accounts WHERE id = %s FOR UPDATE", (owner,))
    vehicle = db.execute("SELECT is_default FROM vehicles WHERE id = %s AND driver_id = %s AND archived_at IS NULL",
                         (vehicle_id, owner)).fetchone()
    if not vehicle:
        raise HTTPException(404, "Vehicle not found.")
    if payload.is_default:
        db.execute("UPDATE vehicles SET is_default = false WHERE driver_id = %s AND archived_at IS NULL AND is_default",
                   (owner,))
    row = db.execute("""
        UPDATE vehicles SET make=%s, model=%s, registration_number=%s, battery_kwh=%s, connector_type=%s,
            max_ac_kw=%s, max_dc_kw=%s, is_default=%s WHERE id=%s
        RETURNING *
    """, (payload.make, payload.model, payload.registration_number.upper(), payload.battery_kwh,
          payload.connector_type, payload.max_ac_kw, payload.max_dc_kw, payload.is_default or vehicle["is_default"], vehicle_id)).fetchone()
    db.commit()
    return VehicleSummary.model_validate(row)


@router.delete("/driver/vehicles/{vehicle_id}", status_code=204)
def archive_vehicle(vehicle_id: UUID, driver: Driver, db: Db) -> None:
    owner = driver["id"]
    db.execute("SELECT id FROM accounts WHERE id = %s FOR UPDATE", (owner,))
    row = db.execute("""
        UPDATE vehicles SET archived_at = now() WHERE id = %s AND driver_id = %s AND archived_at IS NULL
        RETURNING is_default
    """, (vehicle_id, owner)).fetchone()
    if not row:
        raise HTTPException(404, "Vehicle not found.")
    if row["is_default"]:
        db.execute("""
            UPDATE vehicles SET is_default = true WHERE id = (
                SELECT id FROM vehicles WHERE driver_id = %s AND archived_at IS NULL ORDER BY created_at, id LIMIT 1
            )
        """, (owner,))
    db.commit()


@router.get("/driver/favorites")
def favorites(driver: Driver, db: Db) -> list[dict]:
    return db.execute("""
        SELECT s.id, r.name, coalesce(r.public_area, CASE WHEN r.station_type = 'authorized' THEN r.address ELSE 'Private location' END) AS location,
               s.availability_status,
               r.is_published AND s.availability_status = 'active' AND s.archived_at IS NULL AND EXISTS (
                   SELECT 1 FROM chargers c JOIN charger_revisions cr ON cr.charger_id = c.id AND cr.is_published
                   WHERE c.station_id = s.id AND c.availability_status = 'active' AND c.archived_at IS NULL
               ) AS bookable
        FROM station_favorites f JOIN stations s ON s.id = f.station_id JOIN LATERAL (
            SELECT name, public_area, station_type, address, is_published FROM station_revisions
            WHERE station_id = s.id
            ORDER BY is_published DESC, (approval_status = 'approved') DESC, created_at DESC, id DESC LIMIT 1
        ) r ON true WHERE f.driver_id = %s ORDER BY f.created_at DESC
    """, (driver["id"],)).fetchall()


@router.put("/driver/favorites/{station_id}", status_code=204)
def add_favorite(station_id: UUID, driver: Driver, db: Db) -> None:
    if not db.execute(PUBLIC_CATALOG + " AND s.id = %s LIMIT 1", (station_id,)).fetchone():
        raise HTTPException(404, "Station is unavailable for new favorites.")
    db.execute("INSERT INTO station_favorites (driver_id, station_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
               (driver["id"], station_id))
    db.commit()


@router.delete("/driver/favorites/{station_id}", status_code=204)
def remove_favorite(station_id: UUID, driver: Driver, db: Db) -> None:
    db.execute("DELETE FROM station_favorites WHERE driver_id = %s AND station_id = %s", (driver["id"], station_id))
    db.commit()


REVIEW_FIELDS = """
    SELECT r.booking_id, r.station_id, b.snapshot->>'station_name' AS station_name, r.rating, r.content,
           split_part(a.display_name, ' ', 1) AS reviewer, r.created_at
    FROM station_reviews r JOIN bookings b ON b.id = r.booking_id JOIN accounts a ON a.id = r.driver_id
"""


@router.get("/driver/stations/{station_id}/reviews")
def station_reviews(station_id: UUID, _: Driver, db: Db) -> list[StationReview]:
    if not db.execute(PUBLIC_CATALOG + " AND s.id = %s LIMIT 1", (station_id,)).fetchone():
        raise HTTPException(404, "Station is unavailable.")
    return [StationReview.model_validate(row) for row in db.execute(
        REVIEW_FIELDS + " WHERE r.station_id=%s AND r.removed_at IS NULL ORDER BY r.created_at DESC LIMIT 30",
        (station_id,))]


@router.get("/operator/reviews")
def operator_reviews(operator: Operator, db: Db) -> list[StationReview]:
    return [StationReview.model_validate(row) for row in db.execute(REVIEW_FIELDS + """
        JOIN stations s ON s.id = r.station_id
        WHERE s.operator_id = %s AND r.removed_at IS NULL ORDER BY r.created_at DESC LIMIT 100
    """, (operator["id"],))]


@router.get("/operator/stations/{station_id}/reviews")
def operator_station_reviews(station_id: UUID, operator: Operator, db: Db) -> OperatorStationReviews:
    owned_station(db, operator["id"], station_id)
    rows = db.execute("WITH visible_reviews AS (" + REVIEW_FIELDS + """
        WHERE r.station_id = %s AND r.removed_at IS NULL
    )
    SELECT *, avg(rating) OVER () AS average_rating, count(*) OVER () AS review_count
    FROM visible_reviews ORDER BY created_at DESC, booking_id DESC
    """, (station_id,)).fetchall()
    return OperatorStationReviews(
        average_rating=rows[0]["average_rating"] if rows else None,
        review_count=rows[0]["review_count"] if rows else 0,
        reviews=[StationReview.model_validate(row) for row in rows],
    )


@router.post("/driver/bookings/{booking_id}/review", status_code=204)
def add_review(booking_id: UUID, payload: StationReviewInput, driver: Driver, db: Db) -> None:
    row = db.execute("""
        INSERT INTO station_reviews (booking_id, station_id, driver_id, rating, content)
        SELECT b.id, c.station_id, b.driver_id, %s, %s FROM bookings b JOIN booking_slots sl ON sl.id = b.slot_id
        JOIN chargers c ON c.id = sl.charger_id WHERE b.id = %s AND b.driver_id = %s AND b.status = 'completed'
        ON CONFLICT DO NOTHING RETURNING booking_id
    """, (payload.rating, payload.content or None, booking_id, driver["id"])).fetchone()
    if not row:
        raise HTTPException(409, "A completed booking can receive one review.")
    db.commit()


@router.get("/driver/bookings/{booking_id}/review")
def driver_review(booking_id: UUID, driver: Driver, db: Db) -> dict | None:
    return db.execute("""
        SELECT rating, content, removed_at FROM station_reviews WHERE booking_id = %s AND driver_id = %s
    """, (booking_id, driver["id"])).fetchone()


@router.delete("/driver/bookings/{booking_id}/review", status_code=204)
def remove_review(booking_id: UUID, driver: Driver, db: Db) -> None:
    db.execute("""
        UPDATE station_reviews SET removed_at = now() WHERE booking_id = %s AND driver_id = %s AND removed_at IS NULL
    """, (booking_id, driver["id"]))
    db.commit()


@router.get("/driver/payments")
def driver_payments(driver: Driver, db: Db) -> list[dict]:
    return db.execute("""
        SELECT b.id AS booking_id, p.id AS reference, b.snapshot->>'station_name' AS station_name,
               p.amount_paise, p.status, p.created_at, r.amount_paise AS refund_paise, r.created_at AS refunded_at
        FROM bookings b JOIN payment_attempts p ON p.booking_id = b.id
        LEFT JOIN booking_refunds r ON r.booking_id = b.id AND p.status = 'captured'
        WHERE b.driver_id = %s ORDER BY p.created_at DESC LIMIT 100
    """, (driver["id"],)).fetchall()


@router.get("/driver/payments/activity")
def driver_payment_activity(driver: Driver, db: Db, filters: Annotated[PaymentHistoryFilters, Query()]) -> PaymentActivityPage:
    return payment_activity(db, driver["id"], filters)


def payment_activity(db: Connection, driver_id: UUID, filters: PaymentHistoryFilters) -> PaymentActivityPage:
    if filters.from_date and filters.to_date and filters.from_date > filters.to_date:
        raise HTTPException(422, "The end date must be on or after the start date.")
    try:
        cursor = PaymentActivityPosition.model_validate_json(filters.cursor) if filters.cursor is not None else None
    except ValidationError as exc:
        raise HTTPException(422, "This payment history page link is invalid.") from exc

    rows = db.execute("""
        WITH owned_bookings AS (
            SELECT id, snapshot->>'station_name' AS station_name, confirmed_at, amount_paise
            FROM bookings WHERE driver_id = %(driver)s
        ), activity AS (
            SELECT p.id, b.id AS booking_id, b.station_name, p.amount_paise, p.id AS payment_reference,
                   CASE WHEN p.status = 'captured' THEN 'payment' ELSE 'declined' END AS kind,
                   p.created_at AS occurred_at, g.provider_reference AS gateway_reference, g.provider AS payment_provider,
                   NULL::text AS refund_status
            FROM owned_bookings b JOIN payment_attempts p ON p.booking_id = b.id
            LEFT JOIN gateway_payments g ON g.id = p.gateway_payment_id
            UNION ALL
            SELECT b.id, b.id, b.station_name, r.amount_paise, p.id, 'refund', r.created_at,
                   gr.provider_reference, g.provider, r.status
            FROM owned_bookings b JOIN booking_refunds r ON r.booking_id = b.id
            LEFT JOIN payment_attempts p ON p.booking_id = b.id AND p.status = 'captured'
            LEFT JOIN gateway_payments g ON g.id = p.gateway_payment_id
            LEFT JOIN gateway_refunds gr ON gr.id = r.gateway_refund_id
            UNION ALL
            SELECT b.id, b.id, b.station_name, b.amount_paise, NULL, 'payment', b.confirmed_at, NULL, NULL, NULL
            FROM owned_bookings b
            WHERE b.confirmed_at IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM payment_attempts p WHERE p.booking_id = b.id AND p.status = 'captured'
            )
            UNION ALL
            SELECT g.id, b.id, b.station_name, g.amount_paise, NULL, 'payment', coalesce(g.captured_at, g.created_at), g.provider_reference, g.provider, NULL
            FROM owned_bookings b JOIN gateway_payments g ON g.booking_id = b.id
            WHERE g.status = 'captured' AND NOT g.accepted
            UNION ALL
            SELECT r.id, b.id, b.station_name, r.amount_paise, NULL, 'refund', r.created_at, r.provider_reference, g.provider,
                   CASE WHEN r.status IN ('queued','processing') THEN 'pending' ELSE r.status END
            FROM owned_bookings b JOIN gateway_payments g ON g.booking_id = b.id
            JOIN gateway_refunds r ON r.payment_id = g.id AND r.kind = 'extra_capture'
        )
        SELECT * FROM activity
        WHERE kind = coalesce(%(kind)s, kind)
          AND occurred_at >= coalesce((%(from_date)s::date::timestamp AT TIME ZONE 'Asia/Kolkata'), '-infinity'::timestamptz)
          AND occurred_at < coalesce(((%(to_date)s::date + 1)::timestamp AT TIME ZONE 'Asia/Kolkata'), 'infinity'::timestamptz)
          AND (%(before_at)s::timestamptz IS NULL OR (occurred_at, kind, id) < (%(before_at)s, %(before_kind)s, %(before_id)s))
        ORDER BY occurred_at DESC, kind DESC, id DESC LIMIT %(limit)s
    """, {
        "driver": driver_id, "kind": filters.kind, "from_date": filters.from_date, "to_date": filters.to_date,
        "before_at": cursor.occurred_at if cursor else None, "before_kind": cursor.kind if cursor else None,
        "before_id": cursor.id if cursor else None, "limit": PAYMENT_PAGE_SIZE + 1,
    }).fetchall()
    older_cursor = None
    if len(rows) > PAYMENT_PAGE_SIZE:
        rows.pop()
        older_cursor = PaymentActivityPosition.model_validate(rows[-1]).model_dump_json()
    return PaymentActivityPage(entries=[PaymentActivityEntry.model_validate(row) for row in rows], older_cursor=older_cursor)


@router.get("/notifications")
def notifications(account: CurrentAccount, db: Db) -> list[dict]:
    return db.execute("""
        SELECT id, message, link, created_at, read_at FROM notifications WHERE recipient_id = %s
        ORDER BY created_at DESC LIMIT 50
    """, (account["id"],)).fetchall()


@router.post("/notifications/read", status_code=204)
def read_notifications(account: CurrentAccount, db: Db) -> None:
    db.execute("UPDATE notifications SET read_at = now() WHERE recipient_id = %s AND read_at IS NULL", (account["id"],))
    db.commit()


DIRECTORY_FIELDS = """
    a.id, a.role, a.display_name, a.email, a.email_verified_at, a.phone, a.created_at, a.disabled_at,
    o.name AS company, o.operator_type, coalesce(listings.station_count, 0) AS station_count,
    CASE WHEN a.disabled_at IS NULL THEN 'active' ELSE 'disabled' END AS account_status,
    listings.verification_status,
    (SELECT count(*) FROM vehicles v WHERE v.driver_id = a.id AND v.archived_at IS NULL) AS vehicle_count,
    (SELECT count(*) FROM bookings b WHERE b.driver_id = a.id) AS booking_count
"""
DIRECTORY_ACCOUNTS = """
    FROM accounts a LEFT JOIN operator_profiles o ON o.account_id = a.id
    LEFT JOIN LATERAL (
        SELECT count(*) AS station_count,
               CASE
                 WHEN bool_or(published.id IS NOT NULL) THEN 'approved'
                 WHEN bool_or(latest.approval_status IN ('submitted','resubmitted','under_review')) THEN 'awaiting_review'
                 WHEN bool_or(latest.approval_status = 'approved') THEN 'revoked'
                 WHEN bool_or(latest.approval_status = 'rejected') THEN 'rejected'
                 ELSE 'not_submitted'
               END AS verification_status
        FROM stations s LEFT JOIN station_revisions published ON published.station_id = s.id AND published.is_published
        LEFT JOIN LATERAL (
            SELECT approval_status FROM station_revisions WHERE station_id = s.id
            ORDER BY created_at DESC, id DESC LIMIT 1
        ) latest ON true
        WHERE s.operator_id = a.id AND s.archived_at IS NULL
    ) listings ON a.role = 'operator'
"""


@router.get("/admin/accounts")
def account_directory(
    _: Admin, db: Db, role: Literal["driver", "operator"] = "driver", q: Annotated[str, Query(max_length=120)] = "",
    operator_type: OperatorType | None = None, verification_status: ListingVerification | None = None,
    account_status: AccountStatus | None = None, email_status: Literal["verified", "unverified"] | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 200,
    offset: Annotated[int, Query(ge=0, le=2_147_483_647)] = 0,
) -> list[AccountDirectoryEntry]:
    rows = db.execute("WITH directory AS (SELECT " + DIRECTORY_FIELDS + DIRECTORY_ACCOUNTS + """
        WHERE a.role = %(role)s AND strpos(lower(concat_ws(' ', a.display_name, a.email, a.phone, o.name)), lower(%(q)s)) > 0
    )
    SELECT * FROM directory
    WHERE (%(operator_type)s::text IS NULL OR operator_type = %(operator_type)s)
      AND (%(verification_status)s::text IS NULL OR verification_status = %(verification_status)s)
      AND account_status = coalesce(%(account_status)s, account_status)
      AND (%(email_status)s::text IS NULL OR (email_verified_at IS NOT NULL) = (%(email_status)s = 'verified'))
    ORDER BY created_at DESC, id DESC LIMIT %(limit)s OFFSET %(offset)s
    """, {"role": role, "q": q.strip(), "operator_type": operator_type, "verification_status": verification_status,
          "account_status": account_status, "email_status": email_status, "limit": limit, "offset": offset})
    return [AccountDirectoryEntry.model_validate(row) for row in rows]


@router.get("/admin/accounts/{account_id}")
def account_details(account_id: UUID, admin: Admin, db: Db,
                    payment_cursor: Annotated[str | None, Query(max_length=200)] = None,
                    include_history: bool = True) -> dict:
    account = db.execute("SELECT " + DIRECTORY_FIELDS + DIRECTORY_ACCOUNTS +
                         " WHERE a.id = %s AND a.role IN ('driver','operator')", (account_id,)).fetchone()
    if not account:
        raise HTTPException(404, "Account not found.")
    if account["role"] == "driver":
        account["vehicles"] = db.execute("""
            SELECT make, model, registration_number, connector_type, archived_at FROM vehicles
            WHERE driver_id = %s ORDER BY created_at DESC
        """, (account_id,)).fetchall()
        if include_history:
            account["bookings"] = db.execute(BOOKING_DETAILS + """
                WHERE b.driver_id = %s ORDER BY s.starts_at DESC LIMIT 100
            """, (account_id,)).fetchall()
            account["payments"] = payment_activity(db, account_id, PaymentHistoryFilters(cursor=payment_cursor))
            account["complaints"] = complaint_records(db, admin, driver_id=account_id)
    else:
        account["payout_destination"] = db.execute("SELECT payout_destination FROM operator_profiles WHERE account_id = %s",
                                                    (account_id,)).fetchone()["payout_destination"]
        account["profile_documents"] = operator_documents(db, account_id)
        account["stations"] = db.execute("""
            SELECT s.id, s.availability_status, s.archived_at, r.name, r.address, r.approval_status,
                   (SELECT published.id FROM station_revisions published WHERE published.station_id = s.id AND published.is_published) AS published_revision_id,
                   ARRAY(SELECT cr.id FROM charger_revisions cr JOIN chargers c ON c.id=cr.charger_id
                         WHERE c.station_id=s.id AND cr.is_published
                           AND c.availability_status <> 'suspended') AS charger_approvals
            FROM stations s
            JOIN LATERAL (
                SELECT name, address, approval_status FROM station_revisions WHERE station_id = s.id
                ORDER BY created_at DESC, id DESC LIMIT 1
            ) r ON true WHERE s.operator_id = %s ORDER BY s.created_at DESC
        """, (account_id,)).fetchall()
        stations = {station["id"]: station for station in account["stations"]}
        for station in stations.values():
            station.update(chargers=[], evidence=[], gallery_history=[])
        for row in db.execute("""
            SELECT c.id, c.station_id, c.availability_status, c.archived_at,
                   latest.connector_type, latest.charger_type, latest.power_kw, latest.approval_status
            FROM chargers c JOIN stations s ON s.id = c.station_id
            JOIN LATERAL (
                SELECT connector_type, charger_type, power_kw, approval_status FROM charger_revisions
                WHERE charger_id = c.id ORDER BY created_at DESC, id DESC LIMIT 1
            ) latest ON true
            WHERE s.operator_id = %s AND s.id = ANY(%s) ORDER BY c.created_at, c.id
        """, (account_id, list(stations))):
            stations[row["station_id"]]["chargers"].append(row)
        for row in db.execute("""
            SELECT r.station_id, r.id AS revision_id, r.approval_status, r.is_published, r.created_at,
                   coalesce(jsonb_agg(jsonb_build_object('id', p.id, 'slot', p.slot, 'filename', p.filename) ORDER BY p.slot)
                       FILTER (WHERE p.id IS NOT NULL), '[]'::jsonb) AS photos
            FROM station_revisions r LEFT JOIN station_gallery_photos p ON p.station_revision_id = r.id
            WHERE r.station_id = ANY(%s) GROUP BY r.id ORDER BY r.created_at DESC, r.id DESC
        """, (list(stations),)):
            stations[row["station_id"]]["gallery_history"].append(row)
        for row in db.execute("""
            SELECT p.id, s.id AS station_id, p.filename, p.document_type, p.created_at,
                   CASE WHEN sr.id IS NOT NULL THEN 'station' ELSE 'charger' END AS target,
                   cr.connector_type, coalesce(check_item->>'outcome', v.outcome) AS outcome,
                   coalesce((check_item->>'confidence')::int, v.confidence) AS confidence,
                   CASE WHEN check_item IS NULL THEN v.findings ELSE jsonb_build_array(check_item->>'explanation') END AS findings,
                   v.completed_at
            FROM submission_proofs p LEFT JOIN station_revisions sr ON sr.id = p.station_revision_id
            LEFT JOIN charger_revisions cr ON cr.id = p.charger_revision_id
            LEFT JOIN chargers c ON c.id = cr.charger_id
            JOIN stations s ON s.id = coalesce(sr.station_id, c.station_id)
            LEFT JOIN listing_verifications v ON v.station_revision_id = sr.id OR v.charger_revision_id = cr.id
            LEFT JOIN LATERAL (SELECT item AS check_item FROM jsonb_array_elements(v.checks) AS item
                              WHERE item->>'document_id' = p.id::text LIMIT 1) checked ON true
            WHERE s.operator_id = %s AND s.id = ANY(%s) ORDER BY p.created_at DESC, p.id DESC
        """, (account_id, list(stations))):
            stations[row["station_id"]]["evidence"].append(row)
    return account


@router.get("/admin/accounts/{account_id}/history")
def admin_driver_history(account_id: UUID, admin: Admin, db: Db,
                         booking_cursor: Annotated[str | None, Query(max_length=200)] = None,
                         payment_cursor: Annotated[str | None, Query(max_length=200)] = None,
                         complaint_offset: Annotated[int, Query(ge=0, le=2_147_483_647)] = 0) -> DriverAccountHistory:
    if not db.execute("SELECT 1 FROM accounts WHERE id = %s AND role = 'driver'", (account_id,)).fetchone():
        raise HTTPException(404, "Driver account not found.")
    complaint_page_size = 25
    rows = complaint_records(db, admin, driver_id=account_id,
                             filters=ComplaintHistoryFilters(limit=complaint_page_size + 1, offset=complaint_offset))
    return DriverAccountHistory(
        bookings=driver_history_page(db, account_id, DriverHistoryFilters(cursor=booking_cursor)),
        payments=payment_activity(db, account_id, PaymentHistoryFilters(cursor=payment_cursor)),
        complaints=[ComplaintRecord.model_validate(row) for row in rows[:complaint_page_size]],
        next_complaint_offset=complaint_offset + complaint_page_size if len(rows) > complaint_page_size else None,
    )
