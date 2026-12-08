"""
app/schemas/device.py
Pydantic v2 schemas for device management endpoints.
"""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field, field_validator

from app.schemas.common import UTCDatetime
from app.utils.phone import normalize_phone_e164


def _normalize_sim_phone(v: Optional[str]) -> Optional[str]:
    return normalize_phone_e164(v, strict=True)


class DeviceCreate(BaseModel):
    """Fields required when registering a new device."""

    device_id: str = Field(..., min_length=1, max_length=128, description="Unique hardware identifier (e.g. 'ESP32-001').")
    description: Optional[str] = Field(None, max_length=255)
    sim_phone_number: Optional[str] = Field(None, max_length=32, description="SIM800L GSM SIM phone number installed in this device.")
    patient_id: Optional[int] = Field(None, description="Database PK of the patient to assign this device to.")

    @field_validator("sim_phone_number", mode="before")
    @classmethod
    def validate_sim_phone(cls, v: Optional[str]) -> Optional[str]:
        return _normalize_sim_phone(v)


class DeviceUpdate(BaseModel):
    """All fields are optional – only provided fields are changed."""

    description: Optional[str] = Field(None, max_length=255)
    sim_phone_number: Optional[str] = Field(None, max_length=32)
    patient_id: Optional[int] = None
    is_active: Optional[bool] = None

    @field_validator("sim_phone_number", mode="before")
    @classmethod
    def validate_sim_phone(cls, v: Optional[str]) -> Optional[str]:
        return _normalize_sim_phone(v)


class DevicePublic(BaseModel):
    """Device representation returned to API consumers (no secrets)."""

    model_config = {"from_attributes": True}

    id: int
    device_id: str
    description: Optional[str] = None
    sim_phone_number: Optional[str] = None
    patient_id: Optional[int] = None
    is_active: bool
    api_key_prefix: Optional[str] = None
    api_key_revoked_at: Optional[UTCDatetime] = None
    last_seen: Optional[UTCDatetime] = None
    last_batch_id: Optional[str] = None
    firmware_version: Optional[str] = None
    created_at: UTCDatetime


class DeviceRegisterResponse(DevicePublic):
    """
    Extended response returned *only* at device creation time.
    ``plain_api_key`` is shown once and never again – the application stores
    only the bcrypt hash.
    """

    plain_api_key: str = Field(..., description="Raw API key – store this securely; it will not be shown again.")


class DeviceKeyRotateResponse(BaseModel):
    """Returned when an API key is rotated."""

    device_id: str
    api_key_prefix: str
    plain_api_key: str = Field(..., description="New rotated API key – store this securely; it will not be shown again.")
    rotated_at: UTCDatetime


class DeviceKeyRevokeResponse(BaseModel):
    """Returned when an API key is revoked."""

    device_id: str
    is_revoked: bool
    revoked_at: UTCDatetime
    message: str
