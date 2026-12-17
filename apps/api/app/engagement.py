from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, StringConstraints

from app.auth import Admin, CurrentAccount, Driver, Operator
from app.bookings import BOOKING_DETAILS, PUBLIC_CATALOG
from app.database import Connection, Db
from app.listings import VehicleInput
from app.schemas import VehicleSummary

router = APIRouter(tags=["accounts and engagement"])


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


@router.get("/admin/accounts")
def account_directory(_: Admin, db: Db, role: Literal["driver", "operator"] = "driver",
                      q: Annotated[str, Query(max_length=120)] = "") -> list[dict]:
    return db.execute("""
        SELECT a.id, a.display_name, a.email, a.phone, a.created_at, a.disabled_at, o.name AS company,
               o.operator_type, (SELECT count(*) FROM stations s WHERE s.operator_id = a.id AND s.archived_at IS NULL) AS station_count
        FROM accounts a LEFT JOIN operator_profiles o ON o.account_id = a.id
        WHERE a.role = %s AND strpos(lower(concat_ws(' ', a.display_name, a.email, a.phone, o.name)), lower(%s)) > 0
        ORDER BY a.created_at DESC LIMIT 200
    """, (role, q.strip())).fetchall()


@router.get("/admin/accounts/{account_id}")
def account_details(account_id: UUID, _: Admin, db: Db) -> dict:
    account = db.execute("""
        SELECT a.id, a.role, a.display_name, a.email, a.phone, a.created_at, o.name AS company, o.operator_type
        FROM accounts a LEFT JOIN operator_profiles o ON o.account_id = a.id
        WHERE a.id = %s AND a.role IN ('driver','operator')
    """, (account_id,)).fetchone()
    if not account:
        raise HTTPException(404, "Account not found.")
    if account["role"] == "driver":
        account["vehicles"] = db.execute("""
            SELECT make, model, registration_number, connector_type, archived_at FROM vehicles
            WHERE driver_id = %s ORDER BY created_at DESC
        """, (account_id,)).fetchall()
        account["bookings"] = db.execute(BOOKING_DETAILS + """
            WHERE b.driver_id = %s ORDER BY s.starts_at DESC LIMIT 100
        """, (account_id,)).fetchall()
    else:
        account["stations"] = db.execute("""
            SELECT s.id, s.availability_status, r.name, r.approval_status,
                   (SELECT published.id FROM station_revisions published WHERE published.station_id = s.id AND published.is_published) AS published_revision_id,
                   ARRAY(SELECT cr.id FROM charger_revisions cr JOIN chargers c ON c.id=cr.charger_id
                         WHERE c.station_id=s.id AND cr.is_published AND c.availability_status <> 'suspended') AS charger_approvals
            FROM stations s
            JOIN LATERAL (
                SELECT name, approval_status FROM station_revisions WHERE station_id = s.id
                ORDER BY created_at DESC, id DESC LIMIT 1
            ) r ON true WHERE s.operator_id = %s ORDER BY s.created_at DESC
        """, (account_id,)).fetchall()
    return account
