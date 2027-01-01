from collections import defaultdict
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.account_recovery import router as account_recovery_router
from app.appeal_review import router as appeal_review_router
from app.audit_history import router as audit_history_router
from app.auth import Admin, CurrentAccount, Driver, Operator, router as auth_router
from app.bookings import router as bookings_router
from app.charger_revision_drafts import router as charger_revision_drafts_router
from app.database import Db
from app.document_ai import router as document_ai_router
from app.engagement import router as engagement_router
from app.evidence import router as evidence_router
from app.drafts import router as drafts_router
from app.geocoding import router as geocoding_router
from app.gallery import gallery_by_revision, router as gallery_router
from app.push import router as push_router
from app.listings import router as listings_router
from app.operations import platform_money
from app.operations import router as operations_router
from app.payment_exceptions import router as payment_exceptions_router
from app.payments import router as payments_router
from app.verification import verification_overview
from app.verification import router as verification_router
from app.verification_audits import router as verification_audits_router
from app.withdrawal_history import router as withdrawal_history_router
from app.schemas import AdminOverview, ApprovalSummary, ChargerSummary, Identity, StationSummary, VehicleSummary
from app.tokens import jwt_signing_key


@asynccontextmanager
async def lifespan(_: FastAPI):
    jwt_signing_key()
    yield


app = FastAPI(title="ChargeLink API", version="0.2.0", max_body_size=12 * 1024 * 1024, lifespan=lifespan)


@app.exception_handler(RequestValidationError)
async def invalid_request(_: Request, exc: RequestValidationError) -> JSONResponse:
    # Keep field locations and messages without echoing passwords, tokens or uploaded files.
    return JSONResponse(status_code=422, content={"detail": [
        {"loc": error["loc"], "msg": error["msg"], "type": error["type"]} for error in exc.errors()
    ]})


api = APIRouter(prefix="/api/v1")
api.include_router(auth_router)
api.include_router(account_recovery_router)
api.include_router(listings_router)
api.include_router(document_ai_router)
api.include_router(bookings_router)
api.include_router(payments_router)
api.include_router(payment_exceptions_router)
api.include_router(operations_router)
api.include_router(withdrawal_history_router)
api.include_router(audit_history_router)
api.include_router(appeal_review_router)
api.include_router(engagement_router)
api.include_router(evidence_router)
api.include_router(drafts_router)
api.include_router(charger_revision_drafts_router)
api.include_router(geocoding_router)
api.include_router(gallery_router)
api.include_router(push_router)
api.include_router(verification_router)
api.include_router(verification_audits_router)


@app.get("/health", tags=["infrastructure"])
def health(db: Db) -> dict[str, str]:
    db.execute("SELECT 1")
    return {"status": "ok"}


@api.get("/me", tags=["account"])
def me(account: CurrentAccount) -> Identity:
    return Identity.model_validate(account)


@api.get("/driver/vehicles", tags=["driver"])
def driver_vehicles(driver: Driver, db: Db) -> list[VehicleSummary]:
    return [VehicleSummary.model_validate(row) for row in db.execute("""
        SELECT * FROM vehicles WHERE driver_id = %s AND archived_at IS NULL
        ORDER BY is_default DESC, created_at, id
    """, (driver["id"],))]


@api.get("/operator/stations", tags=["operator"])
def operator_stations(operator: Operator, db: Db) -> list[StationSummary]:
    stations = db.execute("""
        SELECT s.id, r.id AS revision_id, r.name, r.address, r.station_type, r.public_area, r.latitude, r.longitude, r.facilities,
               r.approval_status, s.availability_status,
               (SELECT d.reason FROM approval_decisions d WHERE d.station_revision_id = r.id
                ORDER BY d.created_at DESC, d.id DESC LIMIT 1) AS approval_reason,
               (SELECT d.actor_type FROM approval_decisions d WHERE d.station_revision_id = r.id
                ORDER BY d.created_at DESC, d.id DESC LIMIT 1) AS approval_actor,
               (SELECT v.outcome FROM listing_verifications v WHERE v.station_revision_id=r.id) AS verification_outcome
        FROM stations s JOIN LATERAL (
            SELECT * FROM station_revisions WHERE station_id = s.id ORDER BY created_at DESC, id DESC LIMIT 1
        ) r ON true
        WHERE s.operator_id = %s AND s.archived_at IS NULL ORDER BY r.name, s.id
    """, (operator["id"],)).fetchall()
    by_station = defaultdict(list)
    for row in db.execute("""
        SELECT c.id, c.station_id, c.availability_status, c.archived_at, r.id AS revision_id, r.charger_type, r.connector_type,
               r.power_kw, r.price_per_hour_paise, r.approval_status,
               (SELECT d.reason FROM approval_decisions d WHERE d.charger_revision_id = r.id
                ORDER BY d.created_at DESC, d.id DESC LIMIT 1) AS approval_reason,
               coalesce(r.proposed_schedule, (SELECT jsonb_agg(jsonb_build_object(
                   'weekday', h.weekday, 'opens_at', h.opens_at, 'closes_at', h.closes_at) ORDER BY h.weekday, h.opens_at)
                   FROM charger_operating_hours h WHERE h.charger_id = c.id), '[]'::jsonb) AS schedule
        FROM chargers c JOIN LATERAL (
            SELECT * FROM charger_revisions WHERE charger_id = c.id ORDER BY created_at DESC, id DESC LIMIT 1
        ) r ON true
        WHERE c.station_id = ANY(%s) ORDER BY c.created_at, c.id
    """, ([station["id"] for station in stations],)):
        by_station[row["station_id"]].append(ChargerSummary.model_validate(row))
    galleries = gallery_by_revision(db, [station["revision_id"] for station in stations])
    return [StationSummary(**station, chargers=[charger for charger in by_station[station["id"]] if charger.archived_at is None],
                           retired_chargers=[charger for charger in by_station[station["id"]] if charger.archived_at is not None],
                           photos=galleries.get(station["revision_id"], []))
            for station in stations]


@api.get("/admin/overview", tags=["admin"])
def admin_overview(_: Admin, db: Db) -> AdminOverview:
    counts = db.execute("""
        SELECT (SELECT count(*) FROM operator_profiles) AS operators,
               (SELECT count(*) FROM stations WHERE archived_at IS NULL) AS stations,
               (SELECT count(*) FROM chargers WHERE archived_at IS NULL) AS chargers,
               (SELECT count(*) FROM accounts WHERE role = 'driver' AND disabled_at IS NULL) AS drivers,
               (SELECT count(*) FROM bookings) AS bookings,
               (SELECT count(*) FROM station_revisions r JOIN stations s ON s.id = r.station_id
                LEFT JOIN listing_verifications v ON v.station_revision_id = r.id
                WHERE r.approval_status IN ('submitted','resubmitted','under_review') AND s.archived_at IS NULL
                  AND v.outcome IS DISTINCT FROM 'pending')
               + (SELECT count(*) FROM charger_revisions r JOIN chargers c ON c.id = r.charger_id
                  JOIN stations s ON s.id = c.station_id
                  LEFT JOIN listing_verifications v ON v.charger_revision_id = r.id
                  WHERE r.approval_status IN ('submitted','resubmitted','under_review') AND c.archived_at IS NULL
                    AND s.archived_at IS NULL AND v.outcome IS DISTINCT FROM 'pending')
               + (SELECT count(*) FROM listing_appeals WHERE status = 'requested')
               AS awaiting_review
    """).fetchone()
    decisions = db.execute("""
        SELECT d.decision, d.actor_type, coalesce(sr.name, concat(cr.connector_type, ' charger')) AS target,
               d.reason, d.created_at
        FROM approval_decisions d LEFT JOIN station_revisions sr ON sr.id = d.station_revision_id
        LEFT JOIN charger_revisions cr ON cr.id = d.charger_revision_id ORDER BY d.created_at DESC, d.id DESC LIMIT 8
    """)
    return AdminOverview(
        **counts, money=platform_money(db), verification=verification_overview(db),
        recent_decisions=[ApprovalSummary.model_validate(row) for row in decisions],
    )


app.include_router(api)
