from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, ValidationError

from app.auth import Admin, Operator
from app.database import Connection, Db, Row
from app.operations import AdminWithdrawalRecord, WithdrawalRecord, WithdrawalStatus


router = APIRouter(tags=["withdrawal history"])
PAGE_SIZE = 25
HISTORY_PAGE_SIZE = 10


class WithdrawalHistoryFilters(BaseModel):
    status: WithdrawalStatus | None = None
    cursor: str | None = Field(default=None, max_length=200)


class AdminWithdrawalHistoryFilters(WithdrawalHistoryFilters):
    q: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""


class WithdrawalPosition(BaseModel):
    id: UUID
    created_at: AwareDatetime


class OperatorWithdrawalPage(BaseModel):
    withdrawals: list[WithdrawalRecord]
    older_cursor: str | None


class AdminWithdrawalPage(BaseModel):
    withdrawals: list[AdminWithdrawalRecord]
    older_cursor: str | None


class WithdrawalReviewDetail(BaseModel):
    withdrawal: AdminWithdrawalRecord
    reviewer_name: str | None
    earlier_requests: list[WithdrawalRecord]
    older_cursor: str | None


def history_rows(db: Connection, filters: WithdrawalHistoryFilters, *, operator_id: UUID | None = None,
                 search: str = "", before_request: WithdrawalPosition | None = None) -> tuple[list[Row], str | None]:
    try:
        cursor = WithdrawalPosition.model_validate_json(filters.cursor) if filters.cursor is not None else None
    except ValidationError as error:
        raise HTTPException(422, "This withdrawal history page link is invalid.") from error
    limit = HISTORY_PAGE_SIZE if before_request else PAGE_SIZE
    rows = db.execute("""
        SELECT w.*, o.name AS operator_name FROM withdrawals w
        JOIN operator_profiles o ON o.account_id = w.operator_id
        WHERE (%(operator_id)s::uuid IS NULL OR w.operator_id = %(operator_id)s)
          AND (%(status)s::text IS NULL OR w.status = %(status)s)
          AND (%(cursor_at)s::timestamptz IS NULL OR (w.created_at, w.id) < (%(cursor_at)s, %(cursor_id)s))
          AND (%(request_at)s::timestamptz IS NULL OR (w.created_at, w.id) < (%(request_at)s, %(request_id)s))
          AND (%(q)s = '' OR strpos(lower(o.name), %(q)s) > 0 OR strpos(w.id::text, %(q)s) > 0
               OR strpos(lower(coalesce(w.payout_reference, '')), %(q)s) > 0)
        ORDER BY w.created_at DESC, w.id DESC LIMIT %(limit)s
    """, {
        "operator_id": operator_id, "status": filters.status, "q": search.lower(),
        "cursor_at": cursor.created_at if cursor else None, "cursor_id": cursor.id if cursor else None,
        "request_at": before_request.created_at if before_request else None,
        "request_id": before_request.id if before_request else None, "limit": limit + 1,
    }).fetchall()
    older = None
    if len(rows) > limit:
        rows.pop()
        older = WithdrawalPosition.model_validate(rows[-1]).model_dump_json()
    return rows, older


@router.get("/operator/withdrawals/history")
def operator_withdrawal_history(operator: Operator, db: Db,
                                filters: Annotated[WithdrawalHistoryFilters, Query()]) -> OperatorWithdrawalPage:
    rows, older = history_rows(db, filters, operator_id=operator["id"])
    return OperatorWithdrawalPage(withdrawals=[WithdrawalRecord.model_validate(row) for row in rows], older_cursor=older)


@router.get("/admin/withdrawals/history")
def admin_withdrawal_history(_: Admin, db: Db,
                             filters: Annotated[AdminWithdrawalHistoryFilters, Query()]) -> AdminWithdrawalPage:
    rows, older = history_rows(db, filters, search=filters.q)
    return AdminWithdrawalPage(withdrawals=[AdminWithdrawalRecord.model_validate(row) for row in rows], older_cursor=older)


@router.get("/admin/withdrawals/{request_id}")
def withdrawal_review(request_id: UUID, _: Admin, db: Db,
                      cursor: Annotated[str | None, Query(max_length=200)] = None) -> WithdrawalReviewDetail:
    row = db.execute("""
        SELECT w.*, o.name AS operator_name, reviewer.display_name AS reviewer_name
        FROM withdrawals w JOIN operator_profiles o ON o.account_id = w.operator_id
        LEFT JOIN accounts reviewer ON reviewer.id = w.decided_by
        WHERE w.id = %s
    """, (request_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Withdrawal request not found.")
    request = WithdrawalPosition.model_validate(row)
    earlier, older = history_rows(db, WithdrawalHistoryFilters(cursor=cursor),
                                  operator_id=row["operator_id"], before_request=request)
    return WithdrawalReviewDetail(withdrawal=AdminWithdrawalRecord.model_validate(row), reviewer_name=row["reviewer_name"],
                                  earlier_requests=[WithdrawalRecord.model_validate(item) for item in earlier], older_cursor=older)
