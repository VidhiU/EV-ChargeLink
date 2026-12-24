from collections import defaultdict
from uuid import UUID

from pydantic import BaseModel

from app.database import Connection
from app.schemas import PhotoSlot


class ComplaintPhotoSummary(BaseModel):
    slot: PhotoSlot
    filename: str
    has_preview: bool


def photos_by_complaint(db: Connection, complaint_ids: list[UUID]) -> dict[UUID, list[ComplaintPhotoSummary]]:
    photos = defaultdict(list)
    for row in db.execute("""
        SELECT complaint_id, slot, filename, preview IS NOT NULL AS has_preview
        FROM complaint_photos WHERE complaint_id = ANY(%s) ORDER BY slot
    """, (complaint_ids,)):
        photos[row["complaint_id"]].append(ComplaintPhotoSummary.model_validate(row))
    return photos
