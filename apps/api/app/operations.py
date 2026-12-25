import csv
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from io import StringIO
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, StringConstraints, model_validator
from urllib.parse import quote

from app.auth import Admin, CurrentAccount, Driver, Operator
from app.bookings import IST, driver_booking
from app.complaint_photos import ComplaintPhotoSummary, photos_by_complaint
from app.database import Connection, Db, Row
from app.events import audit, notify, notify_admins
from app.evidence import SampleProof, decode_proof
from app.gallery import normalize_photo
from app.listings import REVIEW_STATES, owned_station
from app.payment_gateway import GatewayError, payout_config, payout_provider
from app.payment_processing import local_event, request_gateway_refund
from app.schemas import AdminMoneySummary, PayoutDestination, PhotoSlot

router = APIRouter(tags=["operations"])
Remark = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]
ComplaintCategory = Literal["charger_fault", "operator_unavailable", "other"]
ComplaintStatus = Literal["raised", "under_review", "rejected", "resolved", "withdrawn"]
ComplaintAssignee = Literal["operator", "admin"]


class Cancellation(BaseModel):
    category: ComplaintCategory
    reason: Remark


class Governance(BaseModel):
    action: Literal["suspend", "close", "reactivate"]
    reason: Remark


class ChargerRetirement(BaseModel):
    reason: Remark


class ComplaintInput(BaseModel):
    category: ComplaintCategory
    description: Remark
    photo: SampleProof | None = None
    photos: list[SampleProof] = Field(default_factory=list, max_length=4)

    @model_validator(mode="after")
    def attachment_input(self):
        if self.photo and self.photos:
            raise ValueError("Use either the single photo field or the multiple photos field.")
        return self


class ComplaintDecision(BaseModel):
    action: Literal["review", "resolve", "reject", "withdraw", "escalate"]
    remark: Annotated[str, StringConstraints(strip_whitespace=True, max_length=600)] = ""


class ComplaintHistoryFilters(BaseModel):
    booking_id: UUID | None = None
    station_id: UUID | None = None
    status: ComplaintStatus | None = None
    category: ComplaintCategory | None = None
    assigned_to: ComplaintAssignee | None = None
    from_date: date | None = None
    to_date: date | None = None
    q: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""
    limit: int | None = Field(default=None, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=2_147_483_647)


class ComplaintEventRecord(BaseModel):
    complaint_id: UUID
    action: str
    remark: str | None
    created_at: datetime
    role: str


class ComplaintRecord(BaseModel):
    id: UUID
    booking_id: UUID
    category: ComplaintCategory
    description: str
    status: ComplaintStatus
    assigned_to: ComplaintAssignee
    appeal_until: datetime | None
    filename: str | None
    photos: list[ComplaintPhotoSummary]
    created_at: datetime
    driver_id: UUID
    station_name: str
    station_id: UUID
    operator_id: UUID
    driver_first_name: str
    events: list[ComplaintEventRecord]


class WithdrawalInput(BaseModel):
    amount_paise: int = Field(gt=0, le=100_000_000_000)


class WithdrawalDecision(BaseModel):
    action: Literal["paid", "rejected"]
    reason: Remark


WithdrawalStatus = Literal["requested", "paid", "rejected"]


class WithdrawalRecord(BaseModel):
    id: UUID
    operator_id: UUID
    amount_paise: int
    balance_at_request_paise: int
    status: WithdrawalStatus
    payout_destination: PayoutDestination
    payout_reference: str | None
    payout_provider: str | None = None
    payout_status: str | None = None
    reason: str | None
    decided_by: UUID | None
    decided_at: datetime | None
    created_at: datetime


class AdminWithdrawalRecord(WithdrawalRecord):
    operator_name: str


EscrowState = Literal["held", "released", "refunded", "refund_pending", "refund_failed"]
CancellationFilter = Literal["any", "operator", "admin"]


class PaymentLedgerFilters(BaseModel):
    state: EscrowState | None = None
    cancellation: CancellationFilter | None = None
    from_date: date | None = None
    to_date: date | None = None


LedgerFilters = Annotated[PaymentLedgerFilters, Depends()]


class PaymentRecord(BaseModel):
    id: UUID
    status: str
    station_name: str
    operator_id: UUID
    operator_name: str
    amount_paise: int
    commission_paise: int
    operator_share_paise: int
    confirmed_at: datetime
    settled_at: datetime | None
    escrow_status: EscrowState
    refunded_at: datetime | None
    refund_amount_paise: int | None
    cancellation_reason: str | None
    cancelled_at: datetime | None = None
    cancelled_by_role: str | None = None
    payment_provider: str | None = None
    payment_reference: str | None = None
    refund_reference: str | None = None


class WalletSummary(BaseModel):
    pending_paise: int
    released_paise: int
    reserved_paise: int
    redeemable_paise: int
    paid_paise: int
    commission_paise: int
    minimum_withdrawal_paise: int
    payout_destination: PayoutDestination
    withdrawals: list[WithdrawalRecord]


class PlatformSettings(BaseModel):
    commission_bps: int = Field(ge=0, le=10000)
    hold_minutes: int = Field(ge=1, le=60)
    escrow_hours: int = Field(ge=1, le=168)
    advance_days: int = Field(ge=1, le=90)
    escalation_hours: int = Field(ge=1, le=168)
    minimum_withdrawal_paise: int = Field(gt=0, le=100_000_000_000)


BOOKING_OWNER = """
    SELECT b.*, sl.starts_at, s.id AS station_id, s.operator_id
    FROM bookings b JOIN booking_slots sl ON sl.id = b.slot_id
    JOIN chargers c ON c.id = sl.charger_id JOIN stations s ON s.id = c.station_id
"""


def refund_booking(db: Connection, booking: Row, reason: str) -> None:
    if db.execute("SELECT 1 FROM booking_refunds WHERE booking_id = %s", (booking["id"],)).fetchone():
        return
    payment = db.execute("""
        SELECT g.* FROM payment_attempts p JOIN gateway_payments g ON g.id = p.gateway_payment_id
        WHERE p.booking_id = %s AND p.status = 'captured' AND g.accepted
    """, (booking["id"],)).fetchone()
    if payment:
        request_gateway_refund(db, payment, booking, reason, "booking")
        return
    result = db.execute("""
        INSERT INTO booking_refunds (booking_id, amount_paise, reason) VALUES (%s,%s,%s)
        ON CONFLICT (booking_id) DO NOTHING RETURNING booking_id
    """, (booking["id"], booking["amount_paise"], reason)).fetchone()
    if result:
        notify(db, booking["driver_id"], f"refund:{booking['id']}", "Your test payment was refunded.",
               f"/driver/bookings/{booking['id']}")


def cancel_booking(db: Connection, booking: Row, actor_id: UUID, reason: str) -> None:
    db.execute("UPDATE bookings SET status = 'cancelled', cancelled_at = now(), cancellation_reason = %s WHERE id = %s",
               (reason, booking["id"]))
    complaint = db.execute("""
        UPDATE complaints SET status = 'resolved', appeal_until = NULL
        WHERE booking_id = %s AND status NOT IN ('resolved','withdrawn') RETURNING id
    """, (booking["id"],)).fetchone()
    if complaint:
        db.execute("INSERT INTO complaint_events (id, complaint_id, actor_id, action, remark) VALUES (%s,%s,%s,%s,%s)",
                   (uuid4(), complaint["id"], actor_id, "resolved", "Booking cancelled and a full refund requested."))
    refund_booking(db, booking, reason)
    notify(db, booking["driver_id"], f"cancel:{booking['id']}", f"Your booking was cancelled. {reason}",
           f"/driver/bookings/{booking['id']}")
    notify(db, booking["operator_id"], f"cancel:{booking['id']}", f"A booking was cancelled. {reason}", "/operator/bookings")
    notify_admins(db, f"cancel:{booking['id']}", f"A booking was cancelled. {reason}", "/admin/payments?cancellation=any")
    audit(db, "booking_cancelled", booking["id"], actor_id, reason)


@router.post("/operator/bookings/{booking_id}/cancel", status_code=204)
def operator_cancel(booking_id: UUID, payload: Cancellation, operator: Operator, db: Db) -> None:
    booking = db.execute(BOOKING_OWNER + " WHERE b.id = %s AND s.operator_id = %s FOR UPDATE OF b",
                         (booking_id, operator["id"])).fetchone()
    if booking is None:
        raise HTTPException(404, "Booking not found.")
    if booking["status"] == "cancelled":
        return
    if booking["status"] != "confirmed" or booking["starts_at"] + timedelta(hours=1) <= datetime.now(UTC):
        raise HTTPException(409, "Only confirmed bookings can be cancelled before the slot ends.")
    cancel_booking(db, booking, operator["id"], f"{payload.category.replace('_', ' ')} — {payload.reason}")
    db.commit()


@router.post("/operator/stations/{station_id}/availability/{status}", status_code=204)
def station_pause(station_id: UUID, status: Literal["active", "paused"], operator: Operator, db: Db) -> None:
    result = db.execute("""
        UPDATE stations SET availability_status = %s
        WHERE id = %s AND operator_id = %s AND archived_at IS NULL AND availability_status IN ('active','paused')
        RETURNING id
    """, (status, station_id, operator["id"])).fetchone()
    if not result:
        raise HTTPException(409, "Only your active or paused stations can be changed.")
    db.commit()


@router.post("/operator/chargers/{charger_id}/availability/{status}", status_code=204)
def charger_pause(charger_id: UUID, status: Literal["active", "paused"], operator: Operator, db: Db) -> None:
    result = db.execute("""
        UPDATE chargers c SET availability_status = %s FROM stations s
        WHERE c.id = %s AND c.station_id = s.id AND s.operator_id = %s
          AND s.archived_at IS NULL AND c.archived_at IS NULL AND c.availability_status IN ('active','paused')
        RETURNING c.id
    """, (status, charger_id, operator["id"])).fetchone()
    if not result:
        raise HTTPException(409, "Only your active or paused chargers can be changed.")
    db.commit()


@router.post("/operator/chargers/{charger_id}/retire", status_code=204)
def retire_charger(charger_id: UUID, payload: ChargerRetirement, operator: Operator, db: Db) -> None:
    charger = db.execute("""
        SELECT c.id, c.station_id, c.archived_at FROM chargers c JOIN stations s ON s.id = c.station_id
        WHERE c.id = %s AND s.operator_id = %s AND s.archived_at IS NULL FOR UPDATE OF c
    """, (charger_id, operator["id"])).fetchone()
    if charger is None:
        raise HTTPException(404, "Charger not found.")
    if charger["archived_at"] is not None:
        return
    if db.execute("""
        SELECT 1 FROM charger_revisions r LEFT JOIN approval_decisions d ON d.charger_revision_id = r.id
        LEFT JOIN listing_appeals a ON a.decision_id = d.id
        WHERE r.charger_id = %s AND (r.approval_status = ANY(%s) OR a.status = 'requested') LIMIT 1
    """, (charger_id, list(REVIEW_STATES))).fetchone():
        raise HTTPException(409, "Wait for the pending charger review or appeal to finish before retiring it.")

    # Checkout takes a shared listing lock before making a hold. Lock its bookings as well,
    # so a payment that races retirement either confirms first or sees an expired hold.
    bookings = db.execute(BOOKING_OWNER + """
        WHERE c.id = %s AND (b.status = 'pending_payment' OR
            (b.status = 'confirmed' AND sl.starts_at + interval '1 hour' > now()))
        ORDER BY b.id FOR UPDATE OF b
    """, (charger_id,)).fetchall()
    if any(booking["status"] == "confirmed" for booking in bookings):
        raise HTTPException(409, "Finish or cancel this charger's current and upcoming confirmed bookings before retiring it.")
    for booking in bookings:
        db.execute("UPDATE bookings SET status = 'expired' WHERE id = %s", (booking["id"],))
        notify(db, booking["driver_id"], f"expired:{booking['id']}", "This charger was retired. Your unpaid hold has ended.",
               f"/driver/bookings/{booking['id']}")

    db.execute("UPDATE chargers SET archived_at = now() WHERE id = %s", (charger_id,))
    audit(db, "charger_retired", charger_id, operator["id"], payload.reason,
          {"station_id": str(charger["station_id"]), "expired_holds": len(bookings)})
    notify_admins(db, f"charger:retired:{charger_id}", "An operator retired a charger.",
                  f"/admin/accounts/{operator['id']}")
    db.commit()


@router.post("/admin/stations/{station_id}/governance", status_code=204)
def govern_station(station_id: UUID, payload: Governance, admin: Admin, db: Db) -> None:
    station = db.execute("SELECT * FROM stations WHERE id = %s AND archived_at IS NULL FOR UPDATE",
                         (station_id,)).fetchone()
    if not station:
        raise HTTPException(404, "Station not found.")
    target = {"suspend": "suspended", "close": "closed", "reactivate": "active"}[payload.action]
    if station["availability_status"] == target:
        return
    if station["availability_status"] == "closed" or (target == "active" and station["availability_status"] != "suspended"):
        raise HTTPException(409, "This station cannot make that status change.")
    db.execute("UPDATE stations SET availability_status = %s WHERE id = %s", (target, station_id))
    if target != "active":
        bookings = db.execute(BOOKING_OWNER + """
            WHERE s.id = %s AND b.status IN ('pending_payment','confirmed') AND sl.starts_at >= now()
            ORDER BY b.id FOR UPDATE OF b
        """, (station_id,)).fetchall()
        for booking in bookings:
            if booking["status"] == "confirmed":
                cancel_booking(db, booking, admin["id"], payload.reason)
            else:
                db.execute("UPDATE bookings SET status = 'expired' WHERE id = %s", (booking["id"],))
    audit(db, f"station_{target}", station_id, admin["id"], payload.reason)
    notify(db, station["operator_id"], f"station:{station_id}:{uuid4()}",
           f"Your station is {target}. {payload.reason}", f"/operator/stations/{station_id}")
    db.commit()


@router.post("/driver/bookings/{booking_id}/complaint", status_code=201)
def report_issue(booking_id: UUID, payload: ComplaintInput, driver: Driver, db: Db) -> dict:
    booking = driver_booking(db, driver["id"], booking_id, lock=True)
    if booking["status"] != "confirmed" or not booking["starts_at"] <= datetime.now(UTC) < booking["release_eligible_at"]:
        raise HTTPException(409, "You can report an issue from the slot start until the escrow window closes.")
    if db.execute("SELECT 1 FROM complaints WHERE booking_id = %s", (booking_id,)).fetchone():
        raise HTTPException(409, "This booking already has a complaint.")
    uploads = [payload.photo] if payload.photo else payload.photos
    photos = [(photo.filename, decode_proof(photo), normalize_photo(photo, label="Complaint")) for photo in uploads]
    complaint = uuid4()
    db.execute("""
        INSERT INTO complaints (id, booking_id, category, description) VALUES (%s,%s,%s,%s)
    """, (complaint, booking_id, payload.category, payload.description))
    for slot, (filename, content, preview) in enumerate(photos, start=1):
        db.execute("""
            INSERT INTO complaint_photos (complaint_id, slot, filename, content, preview) VALUES (%s,%s,%s,%s,%s)
        """, (complaint, slot, filename, content, preview))
    db.execute("INSERT INTO complaint_events (id, complaint_id, actor_id, action) VALUES (%s,%s,%s,'raised')",
               (uuid4(), complaint, driver["id"]))
    owner = db.execute(BOOKING_OWNER + " WHERE b.id = %s", (booking_id,)).fetchone()
    notify(db, owner["operator_id"], f"complaint:{complaint}:raised", "A driver reported a charging issue.", "/operator/complaints")
    db.commit()
    return {"id": str(complaint)}


COMPLAINT_DETAILS = """
    SELECT q.id, q.booking_id, q.category, q.description, q.status, q.assigned_to, q.appeal_until,
           q.created_at, b.driver_id, b.snapshot->>'station_name' AS station_name, t.id AS station_id, t.operator_id,
           split_part(a.display_name, ' ', 1) AS driver_first_name
    FROM complaints q JOIN bookings b ON b.id = q.booking_id JOIN accounts a ON a.id = b.driver_id
    JOIN booking_slots s ON s.id = b.slot_id JOIN chargers c ON c.id = s.charger_id
    JOIN stations t ON t.id = c.station_id
"""
COMPLAINT_ACCESS = """
    AND (%s = 'admin' OR (%s = 'operator' AND t.operator_id = %s) OR (%s = 'driver' AND b.driver_id = %s))
"""


def complaint_access(actor: Row) -> tuple:
    return actor["role"], actor["role"], actor["id"], actor["role"], actor["id"]


@router.get("/complaints")
def complaints(actor: CurrentAccount, db: Db, filters: Annotated[ComplaintHistoryFilters, Query()]) -> list[ComplaintRecord]:
    rows = complaint_records(db, actor, booking_id=filters.booking_id, station_id=filters.station_id, filters=filters)
    return [ComplaintRecord.model_validate(row) for row in rows]


def complaint_records(db: Connection, actor: Row, *, booking_id: UUID | None = None,
                      station_id: UUID | None = None, driver_id: UUID | None = None,
                      filters: ComplaintHistoryFilters | None = None) -> list[dict]:
    filters = filters or ComplaintHistoryFilters()
    if filters.from_date and filters.to_date and filters.from_date > filters.to_date:
        raise HTTPException(422, "The end date must be on or after the start date.")
    default_limit = 100
    if station_id is not None and actor["role"] == "operator":
        owned_station(db, actor["id"], station_id)
        default_limit = None
    rows = db.execute(COMPLAINT_DETAILS + """
        WHERE q.booking_id = coalesce(%s, q.booking_id) AND t.id = coalesce(%s, t.id)
          AND b.driver_id = coalesce(%s, b.driver_id)
          AND q.status = coalesce(%s, q.status) AND q.category = coalesce(%s, q.category)
          AND q.assigned_to = coalesce(%s, q.assigned_to)
          AND q.created_at >= coalesce(%s::date::timestamp AT TIME ZONE 'Asia/Kolkata', '-infinity'::timestamptz)
          AND q.created_at < coalesce((%s::date + 1)::timestamp AT TIME ZONE 'Asia/Kolkata', 'infinity'::timestamptz)
          AND strpos(lower(concat_ws(' ', b.snapshot->>'station_name', q.booking_id::text)), lower(%s)) > 0
    """ + COMPLAINT_ACCESS + " ORDER BY q.created_at DESC, q.id DESC LIMIT %s OFFSET %s",
        (booking_id, station_id, driver_id, filters.status, filters.category, filters.assigned_to, filters.from_date,
         filters.to_date, filters.q, *complaint_access(actor), filters.limit or default_limit, filters.offset)).fetchall()
    by_complaint = {}
    for row in rows:
        row["events"] = []
        by_complaint[row["id"]] = row
    if rows:
        photos = photos_by_complaint(db, list(by_complaint))
        for row in rows:
            row["photos"] = photos.get(row["id"], [])
            row["filename"] = row["photos"][0].filename if row["photos"] else None
        for event in db.execute("""
            SELECT e.complaint_id, e.action, e.remark, e.created_at, a.role
            FROM complaint_events e JOIN accounts a ON a.id = e.actor_id
            WHERE e.complaint_id = ANY(%s) ORDER BY e.created_at, e.id
        """, (list(by_complaint),)):
            by_complaint[event["complaint_id"]]["events"].append(event)
    return rows


@router.get("/complaints/{complaint_id}/photo", response_class=Response)
def complaint_photo(complaint_id: UUID, actor: CurrentAccount, db: Db) -> Response:
    return complaint_attachment(complaint_id, 1, actor, db)


@router.get("/complaints/{complaint_id}/photos/{slot}", response_class=Response)
def complaint_attachment(complaint_id: UUID, slot: PhotoSlot, actor: CurrentAccount, db: Db,
                         preview: bool = False) -> Response:
    row = db.execute("""
        SELECT p.filename, CASE WHEN %s THEN p.preview ELSE p.content END AS content
        FROM complaint_photos p JOIN complaints q ON p.complaint_id = q.id JOIN bookings b ON b.id = q.booking_id
        JOIN booking_slots s ON s.id = b.slot_id JOIN chargers c ON c.id = s.charger_id JOIN stations t ON t.id = c.station_id
        WHERE q.id = %s AND p.slot = %s
    """ + COMPLAINT_ACCESS, (preview, complaint_id, slot, *complaint_access(actor))).fetchone()
    if not row or row["content"] is None:
        raise HTTPException(404, "Photo not found.")
    disposition = "inline" if preview else f"attachment; filename*=UTF-8''{quote(row['filename'], safe='')}"
    return Response(row["content"], media_type="image/jpeg" if preview else "application/octet-stream", headers={
        "Content-Disposition": disposition,
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
    })


@router.post("/complaints/{complaint_id}/decision", status_code=204)
def decide_complaint(complaint_id: UUID, payload: ComplaintDecision, actor: CurrentAccount, db: Db) -> None:
    entry = db.execute(COMPLAINT_DETAILS + " WHERE q.id = %s " + COMPLAINT_ACCESS,
                       (complaint_id, *complaint_access(actor))).fetchone()
    if not entry:
        raise HTTPException(404, "Complaint not found.")
    booking = db.execute(BOOKING_OWNER + " WHERE b.id = %s FOR UPDATE OF b", (entry["booking_id"],)).fetchone()
    complaint = db.execute("SELECT * FROM complaints WHERE id = %s FOR UPDATE", (complaint_id,)).fetchone()
    state, assignment, until = complaint["status"], complaint["assigned_to"], complaint["appeal_until"]
    action, role, now = payload.action, actor["role"], datetime.now(UTC)
    active = state in ("raised", "under_review")
    appealable = state == "rejected" and until is not None and now < until and assignment == "operator"
    if booking["status"] != "confirmed":
        raise HTTPException(409, "This booking has already been finalized.")
    if role == "driver" and action == "withdraw" and (active or appealable):
        state, until = "withdrawn", None
    elif role == "driver" and action == "escalate" and appealable:
        state, assignment, until = "under_review", "admin", None
        notify_admins(db, f"complaint:{complaint_id}:escalated", "A charging complaint was escalated.", "/admin/complaints")
    elif action == "review" and active and role in ("operator", "admin") and (role == "admin" or assignment == "operator"):
        if state == "under_review":
            return
        state = "under_review"
    elif action in ("resolve", "reject") and active and role == assignment:
        if (role == "admin" or action == "reject") and not payload.remark:
            raise HTTPException(422, "Enter a written remark for this decision.")
        state = "resolved" if action == "resolve" else "rejected"
        if action == "resolve":
            refund_booking(db, booking, payload.remark or "Charging complaint resolved.")
            db.execute("""
                UPDATE bookings SET status = 'completed', settled_at = coalesce(settled_at, now()) WHERE id = %s
                AND EXISTS (SELECT 1 FROM booking_refunds WHERE booking_id = %s AND status = 'processed')
            """, (booking["id"], booking["id"]))
        elif role == "operator":
            hours = db.execute("SELECT escalation_hours FROM platform_settings WHERE id").fetchone()["escalation_hours"]
            until = now + timedelta(hours=hours)
    else:
        raise HTTPException(409, "This action is unavailable for the current complaint status.")
    event = uuid4()
    db.execute("UPDATE complaints SET status = %s, assigned_to = %s, appeal_until = %s WHERE id = %s",
               (state, assignment, until, complaint_id))
    db.execute("INSERT INTO complaint_events (id, complaint_id, actor_id, action, remark) VALUES (%s,%s,%s,%s,%s)",
               (event, complaint_id, actor["id"], action, payload.remark or None))
    for recipient, link in [(booking["driver_id"], f"/driver/bookings/{booking['id']}"),
                            (booking["operator_id"], "/operator/complaints")]:
        notify(db, recipient, f"complaint:{event}", f"Complaint updated to {state.replace('_', ' ')}.", link)
    audit(db, f"complaint_{action}", complaint_id, actor["id"], payload.remark or None)
    db.commit()


def complete_bookings(db: Connection) -> None:
    candidates = db.execute(BOOKING_OWNER + """
        WHERE b.status = 'confirmed' AND b.release_eligible_at <= now()
          AND NOT EXISTS (SELECT 1 FROM complaints q WHERE q.booking_id = b.id
              AND (q.status IN ('raised','under_review') OR (q.status = 'rejected' AND q.appeal_until > now())))
          AND NOT EXISTS (SELECT 1 FROM booking_refunds r WHERE r.booking_id = b.id AND r.status <> 'processed')
        ORDER BY b.release_eligible_at LIMIT 100 FOR UPDATE OF b SKIP LOCKED
    """).fetchall()
    for booking in candidates:
        blocked = db.execute("""
            SELECT 1 FROM complaints WHERE booking_id = %s AND
                (status IN ('raised','under_review') OR (status = 'rejected' AND appeal_until > now()))
            UNION ALL SELECT 1 FROM booking_refunds WHERE booking_id = %s AND status <> 'processed'
        """, (booking["id"], booking["id"])).fetchone()
        if blocked:
            continue
        db.execute("UPDATE bookings SET status = 'completed', settled_at = now() WHERE id = %s", (booking["id"],))
        if not db.execute("SELECT 1 FROM booking_refunds WHERE booking_id = %s", (booking["id"],)).fetchone():
            notify(db, booking["operator_id"], f"released:{booking['id']}", "Booking proceeds moved to your redeemable balance.", "/operator/wallet")


def booking_reminders(db: Connection) -> None:
    for row in db.execute("""
        SELECT b.id, b.driver_id FROM bookings b JOIN booking_slots s ON s.id = b.slot_id
        WHERE b.status = 'confirmed' AND s.starts_at > now() AND s.starts_at <= now() + interval '1 hour'
          AND NOT EXISTS (SELECT 1 FROM notifications n WHERE n.recipient_id = b.driver_id
                          AND n.event_key = concat('reminder:', b.id))
        ORDER BY s.starts_at LIMIT 100
    """).fetchall():
        notify(db, row["driver_id"], f"reminder:{row['id']}", "Your charging slot starts in less than an hour.",
               f"/driver/bookings/{row['id']}")


def wallet_totals(db: Connection, operator_id: UUID) -> Row:
    return db.execute("""
        WITH income AS (
            SELECT coalesce(sum(b.amount_paise - b.commission_paise) FILTER (WHERE b.status = 'confirmed' AND r.booking_id IS NULL),0)::bigint AS pending_paise,
                   coalesce(sum(b.amount_paise - b.commission_paise) FILTER (WHERE b.status = 'completed' AND r.booking_id IS NULL),0)::bigint AS released_paise,
                   coalesce(sum(b.commission_paise) FILTER (WHERE b.status = 'completed' AND r.booking_id IS NULL),0)::bigint AS commission_paise
            FROM bookings b JOIN booking_slots sl ON sl.id = b.slot_id JOIN chargers c ON c.id = sl.charger_id
            JOIN stations s ON s.id = c.station_id LEFT JOIN booking_refunds r ON r.booking_id = b.id
            WHERE s.operator_id = %s
        ), payouts AS (
            SELECT coalesce(sum(amount_paise) FILTER (WHERE status IN ('requested','paid')),0)::bigint AS reserved_paise,
                   coalesce(sum(amount_paise) FILTER (WHERE status = 'paid'),0)::bigint AS paid_paise
            FROM withdrawals WHERE operator_id = %s
        )
        SELECT income.*, payouts.*, released_paise - reserved_paise AS redeemable_paise FROM income CROSS JOIN payouts
    """, (operator_id, operator_id)).fetchone()


@router.get("/operator/wallet")
def wallet(operator: Operator, db: Db, withdrawal_limit: Annotated[int, Query(ge=0, le=100)] = 100) -> WalletSummary:
    totals = wallet_totals(db, operator["id"])
    rows = db.execute("SELECT * FROM withdrawals WHERE operator_id = %s ORDER BY created_at DESC, id DESC LIMIT %s",
                      (operator["id"], withdrawal_limit)).fetchall()
    minimum = db.execute("SELECT minimum_withdrawal_paise FROM platform_settings WHERE id").fetchone()
    profile = db.execute("SELECT payout_destination FROM operator_profiles WHERE account_id = %s", (operator["id"],)).fetchone()
    if profile is None:
        raise HTTPException(404, "Operator profile not found.")
    return WalletSummary(**totals, **minimum, **profile, withdrawals=rows)


@router.post("/operator/withdrawals", status_code=201)
def request_withdrawal(payload: WithdrawalInput, operator: Operator, db: Db) -> dict:
    owner = operator["id"]
    profile = db.execute("SELECT payout_destination FROM operator_profiles WHERE account_id = %s FOR UPDATE", (owner,)).fetchone()
    if not profile:
        raise HTTPException(409, "An operator profile is required.")
    balance = wallet_totals(db, owner)["redeemable_paise"]
    minimum = db.execute("SELECT minimum_withdrawal_paise FROM platform_settings WHERE id").fetchone()["minimum_withdrawal_paise"]
    if not minimum <= payload.amount_paise <= balance:
        raise HTTPException(409, "The amount must meet the minimum and fit your redeemable balance.")
    request_id = uuid4()
    db.execute("""
        INSERT INTO withdrawals (id, operator_id, amount_paise, balance_at_request_paise, payout_destination)
        VALUES (%s,%s,%s,%s,%s)
    """, (request_id, owner, payload.amount_paise, balance, profile["payout_destination"]))
    notify_admins(db, f"withdrawal:{request_id}", "A new test withdrawal is ready for review.", f"/admin/withdrawals/{request_id}")
    db.commit()
    return {"id": str(request_id)}


@router.get("/admin/withdrawals")
def withdrawals(_: Admin, db: Db) -> list[AdminWithdrawalRecord]:
    return db.execute("""
        SELECT w.*, o.name AS operator_name FROM withdrawals w JOIN operator_profiles o ON o.account_id = w.operator_id
        ORDER BY (w.status = 'requested') DESC, w.created_at DESC LIMIT 200
    """).fetchall()


@router.post("/admin/withdrawals/{request_id}", status_code=204)
def decide_withdrawal(request_id: UUID, payload: WithdrawalDecision, admin: Admin, db: Db) -> None:
    row = db.execute("SELECT * FROM withdrawals WHERE id = %s FOR UPDATE", (request_id,)).fetchone()
    if not row or row["status"] != "requested" or row["payout_status"] is not None:
        raise HTTPException(409, "This withdrawal has already been processed or is unavailable.")
    if payload.action == "rejected":
        db.execute("UPDATE withdrawals SET status = 'rejected', reason = %s, decided_by = %s, decided_at = now() WHERE id = %s",
                   (payload.reason, admin["id"], request_id))
        notify(db, row["operator_id"], f"withdrawal:{request_id}:rejected", "Your test withdrawal was rejected.", "/operator/withdrawals")
        audit(db, "withdrawal_rejected", request_id, admin["id"], payload.reason)
    else:
        try:
            provider = payout_provider()
            config = payout_config() if provider == "razorpayx_test" else None
        except GatewayError as error:
            raise HTTPException(503, str(error)) from error
        db.execute("""
            UPDATE withdrawals SET reason = %s, decided_by = %s, decided_at = now(), payout_provider = %s,
                payout_status = 'queued', payout_next_check_at = now(), payout_account_number = %s, payout_fund_account_id = %s
            WHERE id = %s
        """, (payload.reason, admin["id"], provider, config.account_number if config else None,
              config.fund_accounts[row["payout_destination"]] if config else None, request_id))
        if provider == "local_test":
            local_event(db, "payout.processed", "payout", {"id": f"DEMO-{request_id}", "amount": row["amount_paise"],
                        "currency": "INR", "status": "processed", "reference_id": str(request_id)})
            audit(db, "withdrawal_paid", request_id, admin["id"], payload.reason)
        else:
            audit(db, "withdrawal_approved", request_id, admin["id"], payload.reason)
            notify(db, row["operator_id"], f"withdrawal:{request_id}:queued", "Your test payout was approved and queued.", "/operator/withdrawals")
    db.commit()


@router.get("/admin/settings")
def settings(_: Admin, db: Db) -> PlatformSettings:
    return PlatformSettings.model_validate(db.execute("SELECT * FROM platform_settings WHERE id").fetchone())


@router.put("/admin/settings")
def update_settings(payload: PlatformSettings, admin: Admin, db: Db) -> PlatformSettings:
    db.execute("""
        UPDATE platform_settings SET commission_bps = %(commission_bps)s, hold_minutes = %(hold_minutes)s,
            escrow_hours = %(escrow_hours)s, advance_days = %(advance_days)s, escalation_hours = %(escalation_hours)s,
            minimum_withdrawal_paise = %(minimum_withdrawal_paise)s WHERE id
    """, payload.model_dump())
    audit(db, "platform_settings_updated", None, admin["id"], data=payload.model_dump())
    db.commit()
    return payload


@router.get("/admin/audit")
def audit_log(_: Admin, db: Db) -> list[dict]:
    return db.execute("""
        SELECT l.*, a.display_name AS actor FROM audit_log l LEFT JOIN accounts a ON a.id = l.actor_id
        ORDER BY l.created_at DESC, l.id DESC LIMIT 200
    """).fetchall()


PAYMENT_RECORDS = """
        SELECT b.id, b.status, b.amount_paise, b.commission_paise, b.confirmed_at, b.cancellation_reason,
               b.cancelled_at, actor.cancelled_by_role,
               b.amount_paise - b.commission_paise AS operator_share_paise, b.settled_at,
               b.snapshot->>'station_name' AS station_name, t.operator_id, o.name AS operator_name,
               CASE WHEN r.status = 'pending' THEN 'refund_pending' WHEN r.status = 'failed' THEN 'refund_failed'
                    WHEN r.booking_id IS NOT NULL THEN 'refunded' WHEN b.status = 'completed' THEN 'released'
                    ELSE 'held' END AS escrow_status,
               CASE WHEN r.gateway_refund_id IS NULL THEN r.created_at ELSE r.processed_at END AS refunded_at,
               r.amount_paise AS refund_amount_paise, gp.provider AS payment_provider, gp.provider_reference AS payment_reference,
               gr.provider_reference AS refund_reference
        FROM bookings b JOIN booking_slots s ON s.id = b.slot_id JOIN chargers c ON c.id = s.charger_id
        JOIN stations t ON t.id = c.station_id JOIN operator_profiles o ON o.account_id = t.operator_id
        LEFT JOIN booking_refunds r ON r.booking_id = b.id
        LEFT JOIN payment_attempts pa ON pa.booking_id = b.id AND pa.status = 'captured'
        LEFT JOIN gateway_payments gp ON gp.id = pa.gateway_payment_id
        LEFT JOIN gateway_refunds gr ON gr.id = r.gateway_refund_id
        LEFT JOIN LATERAL (
            SELECT a.role AS cancelled_by_role FROM audit_log l LEFT JOIN accounts a ON a.id = l.actor_id
            WHERE l.target_id = b.id AND l.action = 'booking_cancelled' AND b.status = 'cancelled'
            ORDER BY l.created_at DESC, l.id DESC LIMIT 1
        ) actor ON true
        WHERE b.confirmed_at IS NOT NULL
"""


PAYMENT_LEDGER_QUERY = "SELECT * FROM (" + PAYMENT_RECORDS + """
    ) payments
    WHERE operator_id = coalesce(%(operator_id)s, operator_id) AND escrow_status = coalesce(%(state)s, escrow_status)
      AND (%(cancellation)s::text IS NULL OR (status = 'cancelled' AND (%(cancellation)s = 'any' OR cancelled_by_role = %(cancellation)s)))
      AND confirmed_at >= coalesce((%(from_date)s::date::timestamp AT TIME ZONE 'Asia/Kolkata'), '-infinity'::timestamptz)
      AND confirmed_at < coalesce(((%(to_date)s::date + 1)::timestamp AT TIME ZONE 'Asia/Kolkata'), 'infinity'::timestamptz)
    ORDER BY confirmed_at DESC, id DESC LIMIT %(limit)s OFFSET %(offset)s
"""


def payment_ledger_params(operator_id: UUID | None, filters: PaymentLedgerFilters,
                          limit: int | None = None, offset: int = 0) -> dict:
    if filters.from_date and filters.to_date and filters.from_date > filters.to_date:
        raise HTTPException(422, "The end date must be on or after the start date.")
    return {**filters.model_dump(), "operator_id": operator_id, "limit": limit, "offset": offset}


def payment_records(db: Connection, operator_id: UUID | None, filters: PaymentLedgerFilters, limit: int, offset: int) -> list[PaymentRecord]:
    params = payment_ledger_params(operator_id, filters, limit, offset)
    return [PaymentRecord.model_validate(row) for row in db.execute(PAYMENT_LEDGER_QUERY, params)]


@router.get("/operator/wallet/entries")
def wallet_entries(operator: Operator, db: Db, filters: LedgerFilters,
                   limit: Annotated[int, Query(ge=1, le=250)] = 25,
                   offset: Annotated[int, Query(ge=0, le=2_147_483_647)] = 0) -> list[PaymentRecord]:
    return payment_records(db, operator["id"], filters, limit, offset)


@router.get("/admin/payments")
def payments(_: Admin, db: Db, filters: LedgerFilters,
             limit: Annotated[int, Query(ge=1, le=250)] = 250,
             offset: Annotated[int, Query(ge=0, le=2_147_483_647)] = 0) -> list[PaymentRecord]:
    return payment_records(db, None, filters, limit, offset)


PAYMENT_CSV_COLUMNS = (
    ("id", "Booking ID"),
    ("station_name", "Station"),
    ("operator_id", "Operator ID"),
    ("operator_name", "Operator"),
    ("status", "Booking status"),
    ("confirmed_at", "Confirmed at (IST)"),
    ("amount_paise", "Gross (paise)"),
    ("commission_paise", "Commission (paise)"),
    ("operator_share_paise", "Operator share (paise)"),
    ("escrow_status", "Escrow status"),
    ("settled_at", "Settled at (IST)"),
    ("refunded_at", "Refunded at (IST)"),
    ("refund_amount_paise", "Refund amount (paise)"),
    ("payment_provider", "Payment provider"),
    ("payment_reference", "Payment gateway reference"),
    ("refund_reference", "Refund gateway reference"),
    ("cancelled_at", "Cancelled at (IST)"),
    ("cancelled_by_role", "Cancelled by"),
    ("cancellation_reason", "Cancellation reason"),
)
CSV_RESPONSE = {200: {"content": {"text/csv": {"schema": {"type": "string", "format": "binary"}}}}}


def csv_cell(value: object) -> object:
    if isinstance(value, datetime):
        return value.astimezone(IST).isoformat()
    if isinstance(value, str) and (value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠"))):
        return "'" + value
    return value


def payment_csv_chunks(db: Connection, params: dict) -> Iterator[str]:
    with db.cursor("payment_ledger_export") as cursor, StringIO(newline="") as buffer:
        cursor.execute(PAYMENT_LEDGER_QUERY, params)
        writer = csv.writer(buffer, quoting=csv.QUOTE_ALL)
        buffer.write("\ufeff")
        writer.writerow(title for _, title in PAYMENT_CSV_COLUMNS)
        while rows := cursor.fetchmany(500):
            writer.writerows([csv_cell(row[key]) for key, _ in PAYMENT_CSV_COLUMNS] for row in rows)
            yield buffer.getvalue()
            buffer.seek(0)
            buffer.truncate(0)
        if buffer.tell():
            yield buffer.getvalue()


def payment_export(db: Connection, operator_id: UUID | None, filters: PaymentLedgerFilters, filename: str) -> StreamingResponse:
    params = payment_ledger_params(operator_id, filters)
    return StreamingResponse(payment_csv_chunks(db, params), media_type="text/csv", headers={
        "Content-Disposition": f'attachment; filename="{filename}"',
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    })


@router.get("/operator/wallet/entries/export", response_class=StreamingResponse, responses=CSV_RESPONSE)
def export_wallet_entries(operator: Operator, db: Db, filters: LedgerFilters) -> StreamingResponse:
    return payment_export(db, operator["id"], filters, "chargelink-earnings.csv")


@router.get("/admin/payments/export", response_class=StreamingResponse, responses=CSV_RESPONSE)
def export_payments(_: Admin, db: Db, filters: LedgerFilters) -> StreamingResponse:
    return payment_export(db, None, filters, "chargelink-payments.csv")


@router.get("/admin/payments/summary")
def payment_summary(_: Admin, db: Db) -> AdminMoneySummary:
    return platform_money(db)


def platform_money(db: Connection) -> AdminMoneySummary:
    row = db.execute("""
        SELECT coalesce(sum(b.amount_paise) FILTER (WHERE b.status = 'confirmed'), 0) AS held_paise,
               coalesce(sum(b.commission_paise) FILTER (WHERE b.status = 'completed'), 0) AS commission_paise,
               (SELECT coalesce(sum(amount_paise), 0) FROM withdrawals WHERE status = 'paid') AS paid_out_paise,
               (SELECT coalesce(sum(amount_paise), 0) FROM booking_refunds WHERE status = 'processed')
                + (SELECT coalesce(sum(amount_paise), 0) FROM gateway_refunds WHERE kind = 'extra_capture' AND status = 'processed') AS refunded_paise,
               (SELECT coalesce(sum(amount_paise), 0) FROM booking_refunds WHERE status = 'pending')
                + (SELECT coalesce(sum(amount_paise), 0) FROM gateway_refunds WHERE kind = 'extra_capture' AND status IN ('queued','processing')) AS refund_pending_paise,
               (SELECT coalesce(sum(amount_paise), 0) FROM booking_refunds WHERE status = 'failed')
                + (SELECT coalesce(sum(amount_paise), 0) FROM gateway_refunds WHERE kind = 'extra_capture' AND status = 'failed') AS refund_failed_paise
        FROM bookings b
        WHERE b.status IN ('confirmed', 'completed')
          AND NOT EXISTS (SELECT 1 FROM booking_refunds r WHERE r.booking_id = b.id)
    """).fetchone()
    return AdminMoneySummary.model_validate(row)
