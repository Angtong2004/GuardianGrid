"""
app/schemas/schemas.py

Pydantic schemas — the "contract" between frontend and backend.

Why separate from models?
  - Models = database shape (what PostgreSQL stores)
  - Schemas = API shape (what the client sends and receives)

They often look similar but serve different purposes.
Never expose raw DB models directly — schemas let you control
exactly what data leaves the API.
"""

from datetime import datetime
from typing import Optional, List
from pydantic import BaseModel, field_validator
import re


# ─────────────────────────────────────────────
#  AUTH
# ─────────────────────────────────────────────

class SendOTPRequest(BaseModel):
    phone: str

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, v):
        # Accept Indian numbers: +91XXXXXXXXXX or 10 digits
        # Normalize to 10-digit format so +919876543210 and 9876543210
        # resolve to the same account.
        cleaned = re.sub(r"[\s\-\(\)]", "", v)
        if cleaned.startswith("+91"):
            cleaned = cleaned[3:]
        elif cleaned.startswith("91") and len(cleaned) == 12:
            cleaned = cleaned[2:]
        if not re.match(r"^[6-9]\d{9}$", cleaned):
            raise ValueError("Enter a valid Indian mobile number")
        return cleaned


class VerifyOTPRequest(BaseModel):
    phone: str
    otp: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: int


# ─────────────────────────────────────────────
#  USER / PROFILE
# ─────────────────────────────────────────────

class UserResponse(BaseModel):
    id: int
    phone: str
    name: Optional[str]
    created_at: datetime
    onboarding_complete: bool = False
    home_address: Optional[str] = None
    home_lat: Optional[float] = None
    home_lon: Optional[float] = None

    model_config = {"from_attributes": True}   # lets us do UserResponse.from_orm(user)


class UpdateProfileRequest(BaseModel):
    name: Optional[str] = None
    onboarding_complete: Optional[bool] = None
    home_address: Optional[str] = None
    home_lat: Optional[float] = None
    home_lon: Optional[float] = None


# ─────────────────────────────────────────────
#  EMERGENCY CONTACTS
# ─────────────────────────────────────────────

class CreateContactRequest(BaseModel):
    name: str
    phone: str

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, v):
        cleaned = re.sub(r"[\s\-\(\)]", "", v)
        if cleaned.startswith("+91"):
            cleaned = cleaned[3:]
        elif cleaned.startswith("91") and len(cleaned) == 12:
            cleaned = cleaned[2:]
        if not re.match(r"^[6-9]\d{9}$", cleaned):
            raise ValueError("Enter a valid Indian mobile number")
        return cleaned


class ContactResponse(BaseModel):
    id: int
    name: str
    phone: str
    created_at: datetime

    model_config = {"from_attributes": True}


# ─────────────────────────────────────────────
#  SOS
# ─────────────────────────────────────────────

class TriggerSOSRequest(BaseModel):
    latitude: float
    longitude: float


class SOSResponse(BaseModel):
    id: int
    latitude: float
    longitude: float
    status: str
    created_at: datetime

    model_config = {"from_attributes": True}


# ─────────────────────────────────────────────
#  LOCATION
# ─────────────────────────────────────────────

class LocationUpdateRequest(BaseModel):
    sos_id: int
    latitude: float
    longitude: float


# ─────────────────────────────────────────────
#  HAVENS
# ─────────────────────────────────────────────

class HavenResponse(BaseModel):
    id: int
    name: str
    latitude: float
    longitude: float
    type: str
    address: Optional[str]
    distance_km: Optional[float] = None   # computed, not stored

    model_config = {"from_attributes": True}


# ─────────────────────────────────────────────
#  GENERIC
# ─────────────────────────────────────────────

class MessageResponse(BaseModel):
    """Simple success/error message."""
    message: str
