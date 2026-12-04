"""
app/schemas/patient.py
Pydantic v2 schemas for patient management endpoints.
"""
from __future__ import annotations

from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from app.schemas.device import DevicePublic
from app.utils.phone import normalize_phone_e164


def _normalize_phone(v: Optional[str]) -> Optional[str]:
    """Normalize patient phone number consistently toward E.164 format."""
    return normalize_phone_e164(v, strict=True)


class PatientCreate(BaseModel):
    """Fields required when registering a new patient."""

    patient_id: str = Field(..., min_length=1, max_length=64, description="Human-readable patient identifier (e.g. 'P001').")
    full_name: str = Field(..., min_length=1, max_length=255)
    age: Optional[int] = Field(None, ge=0, le=150)
    phone_number: Optional[str] = Field(None, max_length=32, description="Patient registered SMS mobile number (e.g. '+8801712345678').")
    notes: Optional[str] = None

    @field_validator("phone_number", mode="before")
    @classmethod
    def validate_phone(cls, v: Optional[str]) -> Optional[str]:
        return _normalize_phone(v)


class PatientUpdate(BaseModel):
    """All fields are optional – only provided fields are changed."""

    full_name: Optional[str] = Field(None, min_length=1, max_length=255)
    age: Optional[int] = Field(None, ge=0, le=150)
    phone_number: Optional[str] = Field(None, max_length=32)
    notes: Optional[str] = None
    is_archived: Optional[bool] = None

    @field_validator("phone_number", mode="before")
    @classmethod
    def validate_phone(cls, v: Optional[str]) -> Optional[str]:
        return _normalize_phone(v)


class PatientPublic(BaseModel):
    """Patient representation returned to API consumers."""

    model_config = {"from_attributes": True}

    id: int
    patient_id: str
    full_name: str
    age: Optional[int] = None
    phone_number: Optional[str] = None
    phone_verified: bool = False
    phone_verified_at: Optional[datetime] = None
    phone_verified_by: Optional[str] = None
    phone_verification_method: Optional[str] = None
    phone_verification_requested_at: Optional[datetime] = None
    phone_verification_expires_at: Optional[datetime] = None
    notes: Optional[str] = None
    is_archived: bool
    device: Optional[DevicePublic] = None
    created_at: datetime
    updated_at: datetime


class PatientPhoneVerifyRequest(BaseModel):
    """Doctor confirmation to verify a patient's registered phone number."""

    method: Literal["manual_clinic_check", "otp_confirmed"] = "manual_clinic_check"
    verification_code: Optional[str] = Field(
        None,
        min_length=4,
        max_length=12,
        description="6-digit SMS verification OTP required when method='otp_confirmed'.",
    )


class PatientPhoneVerificationResponse(BaseModel):
    """Result returned by patient phone verification workflow endpoints."""

    patient_id: str
    phone_number: Optional[str] = None
    phone_verified: bool = False
    phone_verified_at: Optional[datetime] = None
    phone_verified_by: Optional[str] = None
    phone_verification_method: Optional[str] = None
    verification_message_uid: Optional[str] = None
    expires_at: Optional[datetime] = None
    advisory_note: str


class PatientWithDevice(PatientPublic):
    """Extended patient representation that includes assigned devices."""

    devices: List[DevicePublic] = []
