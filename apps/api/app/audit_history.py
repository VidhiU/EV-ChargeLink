from datetime import date
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, ValidationError

from app.auth import Admin
from app.database import Db


router = APIRouter(tags=["audit"])
AuditSource = Literal["admin", "operator", "driver", "ai", "system", "user"]
PAGE_SIZE = 25


class AuditHistoryFilters(BaseModel):
    q: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""
    source: AuditSource | None = None
    target_id: UUID | None = None
    from_date: date | None = None
    to_date: date | None = None
    cursor: str | None = Field(default=None, max_length=200)


class AuditPosition(BaseModel):
    id: UUID
    created_at: AwareDatetime


class AuditHistoryEntry(AuditPosition):
    source: AuditSource
    actor_name: str | None
    action: str
    target_id: UUID | None
    reason: str | None
    data: dict[str, Any]


class AuditHistoryPage(BaseModel):
    entries: list[AuditHistoryEntry]
    older_cursor: str | None


@router.get("/admin/audit/history")
def audit_history(_: Admin, db: Db, filters: Annotated[AuditHistoryFilters, Query()]) -> AuditHistoryPage:
    if filters.from_date and filters.to_date and filters.from_date > filters.to_date:
        raise HTTPException(422, "The end date must be on or after the start date.")
    try:
        cursor = AuditPosition.model_validate_json(filters.cursor) if filters.cursor is not None else None
    except ValidationError as error:
        raise HTTPException(422, "This audit history page link is invalid.") from error

    rows = db.execute("""
        WITH events AS (
            SELECT l.id, l.created_at, l.action, l.target_id, l.reason, l.data, a.display_name AS actor_name,
                   CASE WHEN l.actor_type = 'user' THEN coalesce(a.role, 'user') ELSE l.actor_type END AS source
            FROM audit_log l LEFT JOIN accounts a ON a.id = l.actor_id
        )
        SELECT * FROM events
        WHERE (%(source)s::text IS NULL OR source = %(source)s)
          AND (%(target)s::uuid IS NULL OR target_id = %(target)s)
          AND created_at >= coalesce((%(from_date)s::date::timestamp AT TIME ZONE 'Asia/Kolkata'), '-infinity'::timestamptz)
          AND created_at < coalesce(((%(to_date)s::date + 1)::timestamp AT TIME ZONE 'Asia/Kolkata'), 'infinity'::timestamptz)
          AND (%(before_at)s::timestamptz IS NULL OR (created_at, id) < (%(before_at)s, %(before_id)s))
          AND (%(q)s = ''
               OR strpos(lower(action), %(q)s) > 0
               OR strpos(lower(replace(action, '_', ' ')), %(q)s) > 0
               OR strpos(lower(coalesce(actor_name, '')), %(q)s) > 0
               OR strpos(lower(coalesce(reason, '')), %(q)s) > 0
               OR strpos(coalesce(target_id::text, ''), %(q)s) > 0
               OR strpos(id::text, %(q)s) > 0)
        ORDER BY created_at DESC, id DESC LIMIT %(limit)s
    """, {
        "source": filters.source, "target": filters.target_id, "q": filters.q.lower(),
        "from_date": filters.from_date, "to_date": filters.to_date,
        "before_at": cursor.created_at if cursor else None, "before_id": cursor.id if cursor else None,
        "limit": PAGE_SIZE + 1,
    }).fetchall()
    older_cursor = None
    if len(rows) > PAGE_SIZE:
        rows.pop()
        older_cursor = AuditPosition.model_validate(rows[-1]).model_dump_json()
    return AuditHistoryPage(entries=[AuditHistoryEntry.model_validate(row) for row in rows], older_cursor=older_cursor)
