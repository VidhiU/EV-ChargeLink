from datetime import datetime, time
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints


Role = Literal["driver", "operator", "admin"]
PayoutDestination = Literal["demo_wallet", "demo_bank"]
PHONE_PATTERN = r"^\+[1-9][0-9]{7,14}$"
OPERATOR_PHONE_PATTERN = r"^\+919000001[0-9]{3}$"
Phone = Annotated[str, StringConstraints(strip_whitespace=True, pattern=PHONE_PATTERN)]
Email = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=254)]
ContactEmail = Annotated[str, StringConstraints(strip_whitespace=True, max_length=254,
                                                pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")]
DemoOperatorPhone = Annotated[str, StringConstraints(strip_whitespace=True, pattern=OPERATOR_PHONE_PATTERN)]


def validate_new_password(password: str) -> str:
    if not 12 <= len(password) <= 256 or not password.strip():
        raise ValueError("Use 12 to 256 characters, including at least one non-space character.")
    return password


NewPassword = Annotated[str, StringConstraints(min_length=12, max_length=256), AfterValidator(validate_new_password)]


class PasswordLogin(BaseModel):
    role: Role
    email: Email
    password: Annotated[str, StringConstraints(min_length=1, max_length=256)]


class Identity(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    role: Role
    display_name: str


class SessionStarted(BaseModel):
    token: str = Field(description="Signed JWT access token.")
    token_type: Literal["bearer"] = "bearer"
    expires_at: datetime
    account: Identity


class DriverProfile(BaseModel):
    display_name: str
    phone: str | None
    email: str


class OperatorProfile(BaseModel):
    display_name: str
    company: str
    operator_type: Literal["authorized", "private"]
    phone: str | None
    email: str
    payout_destination: PayoutDestination
    active_station_count: int = 0
    approved_charger_count: int = 0
    average_rating: float | None = None


class VehicleSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    make: str
    model: str
    registration_number: str
    battery_kwh: Decimal
    connector_type: str
    is_default: bool
    max_ac_kw: Decimal | None = None
    max_dc_kw: Decimal | None = None


class OperatingHours(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    weekday: int
    opens_at: time
    closes_at: time | None


class ChargerSummary(BaseModel):
    id: UUID
    revision_id: UUID
    charger_type: str
    connector_type: str
    power_kw: Decimal
    price_per_hour_paise: int
    approval_status: str
    availability_status: str
    approval_reason: str | None = None
    archived_at: datetime | None = None
    schedule: list[OperatingHours] = Field(default_factory=list)


PhotoSlot = Annotated[int, Field(ge=1, le=4)]


class GalleryPhoto(BaseModel):
    id: UUID
    slot: PhotoSlot
    filename: str


class StationSummary(BaseModel):
    id: UUID
    revision_id: UUID
    name: str
    address: str
    approval_status: str
    availability_status: str
    station_type: str
    public_area: str | None
    latitude: Decimal
    longitude: Decimal
    facilities: list[str]
    approval_reason: str | None = None
    approval_actor: str | None = None
    verification_outcome: str | None = None
    photos: list[GalleryPhoto] = Field(default_factory=list)
    chargers: list[ChargerSummary]
    retired_chargers: list[ChargerSummary] = Field(default_factory=list)


class ApprovalSummary(BaseModel):
    decision: str
    actor_type: str
    target: str
    reason: str
    created_at: datetime


class AdminMoneySummary(BaseModel):
    held_paise: int
    commission_paise: int
    paid_out_paise: int
    refunded_paise: int
    refund_pending_paise: int = 0
    refund_failed_paise: int = 0


class VerificationActivity(BaseModel):
    auto_approved: int
    auto_rejected: int
    escalated: int
    errors: int
    average_seconds: float | None


class VerificationError(BaseModel):
    id: UUID
    station_name: str
    target: Literal["station", "charger"]
    findings: list[str]
    completed_at: datetime


class VerificationOverview(BaseModel):
    today: VerificationActivity
    last_30_days: VerificationActivity
    recent_errors: list[VerificationError]


class AdminOverview(BaseModel):
    operators: int
    stations: int
    chargers: int
    drivers: int
    bookings: int
    awaiting_review: int
    money: AdminMoneySummary
    verification: VerificationOverview
    recent_decisions: list[ApprovalSummary]
