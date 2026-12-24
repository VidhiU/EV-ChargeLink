from collections import defaultdict
from io import BytesIO
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Response
from PIL import Image, ImageOps
from pydantic import BaseModel, Field, model_validator

from app.auth import CurrentAccount
from app.database import Connection, Db
from app.evidence import SampleProof, decode_proof
from app.schemas import GalleryPhoto, PhotoSlot


router = APIRouter(tags=["station gallery"])


class GalleryUpload(SampleProof):
    slot: PhotoSlot


class GalleryChanges(BaseModel):
    photos: list[GalleryUpload] = Field(default_factory=list, max_length=4)
    remove_photo_slots: list[PhotoSlot] = Field(default_factory=list, max_length=4)

    @model_validator(mode="after")
    def distinct_photo_slots(self):
        if len({photo.slot for photo in self.photos}) != len(self.photos):
            raise ValueError("Attach one gallery photo per slot.")
        if len(set(self.remove_photo_slots)) != len(self.remove_photo_slots):
            raise ValueError("Select each photo to remove only once.")
        return self


class DraftGalleryPhoto(BaseModel):
    slot: PhotoSlot
    filename: str


def normalize_photo(photo: SampleProof, *, label: str = "Gallery") -> bytes:
    content = decode_proof(photo)
    try:
        with Image.open(BytesIO(content), formats=("JPEG", "PNG", "WEBP")) as source:
            if source.width * source.height > 20_000_000 or getattr(source, "n_frames", 1) != 1:
                raise ValueError("Image is too large or animated.")
            upright = ImageOps.exif_transpose(source)
            upright.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
            # Copy only pixels into a new image so EXIF, GPS, comments and other metadata cannot be published.
            pixels = upright.convert("RGBA")
            clean = Image.new("RGB", pixels.size, "white")
            clean.paste(pixels, mask=pixels.getchannel("A"))
            output = BytesIO()
            clean.save(output, format="JPEG", quality=85, optimize=True)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise HTTPException(422, f"{label} photos must be valid, still JPEG, PNG or WebP images up to 20 megapixels.") from exc
    if output.tell() > 2 * 1024 * 1024:
        raise HTTPException(422, f"Choose a smaller {label.lower()} photo.")
    return output.getvalue()


def save_gallery(db: Connection, revision_id: UUID, previous_id: UUID | None, changes: GalleryChanges) -> None:
    excluded = set(changes.remove_photo_slots) | {photo.slot for photo in changes.photos}
    if previous_id is not None:
        for photo in db.execute("""
            SELECT slot, filename, content FROM station_gallery_photos
            WHERE station_revision_id = %s AND NOT (slot = ANY(%s)) ORDER BY slot
        """, (previous_id, list(excluded))):
            db.execute("""
                INSERT INTO station_gallery_photos (id, station_revision_id, slot, filename, content)
                VALUES (%s, %s, %s, %s, %s)
            """, (uuid4(), revision_id, photo["slot"], photo["filename"], photo["content"]))
    for photo in changes.photos:
        db.execute("""
            INSERT INTO station_gallery_photos (id, station_revision_id, slot, filename, content)
            VALUES (%s, %s, %s, %s, %s)
        """, (uuid4(), revision_id, photo.slot, photo.filename, normalize_photo(photo)))


def gallery_by_revision(db: Connection, revision_ids: list[UUID]) -> dict[UUID, list[GalleryPhoto]]:
    galleries = defaultdict(list)
    for row in db.execute("""
        SELECT id, station_revision_id, slot, filename FROM station_gallery_photos
        WHERE station_revision_id = ANY(%s) ORDER BY slot
    """, (revision_ids,)):
        galleries[row["station_revision_id"]].append(GalleryPhoto.model_validate(row))
    return galleries


def gallery_requires_review(db: Connection, revision_id: UUID) -> bool:
    return db.execute("""
        WITH proposed AS (
            SELECT p.slot, p.content, r.station_type FROM station_gallery_photos p
            JOIN station_revisions r ON r.id = p.station_revision_id WHERE r.id = %s
        ), published AS (
            SELECT p.slot, p.content, r.station_type FROM station_gallery_photos p
            JOIN station_revisions r ON r.id = p.station_revision_id AND r.is_published
            JOIN station_revisions submitted ON submitted.station_id = r.station_id WHERE submitted.id = %s
        )
        SELECT EXISTS (
            SELECT 1 FROM proposed a FULL JOIN published b USING (slot)
            WHERE a.content IS DISTINCT FROM b.content OR a.station_type IS DISTINCT FROM b.station_type
        ) AS changed
    """, (revision_id, revision_id)).fetchone()["changed"]


@router.get("/station-photos/{photo_id}", response_class=Response)
def station_photo(photo_id: UUID, account: CurrentAccount, db: Db) -> Response:
    photo = db.execute("""
        SELECT p.content FROM station_gallery_photos p JOIN station_revisions r ON r.id = p.station_revision_id
        JOIN stations s ON s.id = r.station_id WHERE p.id = %(photo)s AND (
            %(role)s = 'admin' OR (%(role)s = 'operator' AND s.operator_id = %(account)s) OR (
                %(role)s = 'driver' AND r.is_published AND s.archived_at IS NULL AND s.availability_status = 'active'
                AND EXISTS (SELECT 1 FROM vehicles WHERE driver_id = %(account)s AND archived_at IS NULL)
                AND EXISTS (SELECT 1 FROM chargers c JOIN charger_revisions cr ON cr.charger_id = c.id AND cr.is_published
                    WHERE c.station_id = s.id AND c.archived_at IS NULL AND c.availability_status = 'active')
            )
        )
    """, {"photo": photo_id, "role": account["role"], "account": account["id"]}).fetchone()
    if photo is None:
        raise HTTPException(404, "Station photo not found.")
    return Response(photo["content"], media_type="image/jpeg", headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
    })
