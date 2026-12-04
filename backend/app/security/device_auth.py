"""
app/security/device_auth.py
Scalable, prefixed API-key generation, O(1) indexed lookup, rotation, and revocation for IoT devices.

Key structure:
    rhm_<key_id>_<secret>
    Example: rhm_9f4e2a1b7c8d0e3f_K7zX1v9AbC2dE4fG6hI8jK0lM2nO4pQ6rS8tU0vW2xY

- <key_id> is an indexed 16-character public identifier for O(1) database lookup.
- <secret> is a high-entropy 256-bit cryptographically random token.
- Only the bcrypt hash of <secret> is stored in the database.
- Key rotation and revocation are fully supported.
"""
from __future__ import annotations

import bcrypt
import logging
import secrets
from datetime import datetime, timezone
from typing import Optional, Tuple

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_db
from app.models.audit import AuditEvent
from app.models.device import Device

logger = logging.getLogger(__name__)


def generate_device_api_key() -> Tuple[str, str, str, str]:
    """
    Generate a scalable prefixed device API key.

    Returns:
        tuple: (full_api_key, key_id, prefix, secret)
    """
    key_id = secrets.token_hex(8)  # 16 hex characters
    secret = secrets.token_urlsafe(32)  # ~43 characters URL-safe
    prefix = f"rhm_{key_id}"
    full_api_key = f"rhm_{key_id}_{secret}"
    return full_api_key, key_id, prefix, secret


def hash_device_api_key(secret: str) -> str:
    """Return the bcrypt hash of the secret portion of an API key."""
    secret_bytes = secret.encode("utf-8")[:72]
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(secret_bytes, salt).decode("utf-8")


def verify_device_api_key(secret: str, hashed: str) -> bool:
    """Constant-time verification of raw secret against stored bcrypt hash."""
    try:
        secret_bytes = secret.encode("utf-8")[:72]
        hash_bytes = hashed.encode("utf-8")
        return bcrypt.checkpw(secret_bytes, hash_bytes)
    except Exception:
        return False


async def get_device_from_api_key(
    api_key: str,
    db: AsyncSession,
) -> Optional[Device]:
    """
    Scalable O(1) device lookup by API key.
    
    1. Extracts key_id prefix from 'rhm_<key_id>_<secret>'
    2. Performs indexed SELECT using api_key_id
    3. Verifies secret hash against device.api_key_hash
    4. Enforces device.is_active and api_key_revoked_at is None
    5. Falls back to legacy key verification for backwards compatibility
    """
    if not api_key:
        return None

    api_key = api_key.strip()

    # Prefixed indexed O(1) Lookup: rhm_<key_id>_<secret>
    if api_key.startswith("rhm_") and api_key.count("_") >= 2:
        parts = api_key.split("_", 2)
        key_id = parts[1]
        secret = parts[2]

        stmt = select(Device).where(
            Device.api_key_id == key_id,
            Device.is_active.is_(True),
            Device.api_key_revoked_at.is_(None),
        )
        res = await db.execute(stmt)
        device = res.scalar_one_or_none()

        if device is not None and verify_device_api_key(secret, device.api_key_hash):
            return device

        # Key ID found but invalid secret
        if device is not None:
            logger.warning(
                "Failed secret verification for device ID %s (key_id=%s)",
                device.device_id,
                key_id,
            )
        return None

    # Legacy unindexed O(N) sequential bcrypt scan is deprecated and disabled for performance & security.
    # All devices must present a standard rhm_<key_id>_<secret> key.
    logger.warning("Rejected invalid or non-prefixed API key format.")
    return None


async def get_authenticated_device(
    device_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_device_api_key: str = Header(
        ...,
        alias="X-Device-API-Key",
        description="Device API key issued at registration (rhm_<key_id>_<secret>).",
    ),
) -> Device:
    """
    FastAPI dependency for authenticated device endpoints scoped to ``/{device_id}/...``.

    Enforces:
    1. Valid, active, non-revoked ``X-Device-API-Key``.
    2. Exact match between the API key owner's ``device_id`` and the URL ``device_id``.
    3. Device active flag is True.
    """
    client_ip = request.client.host if request.client else None
    device = await get_device_from_api_key(x_device_api_key, db)

    if not device:
        audit = AuditEvent(
            event_type="auth_failed",
            actor_type="device",
            actor_id=device_id,
            resource_type="device",
            resource_id=device_id,
            detail="Failed device messaging authentication: invalid, missing, or revoked API key.",
            ip_address=client_ip,
        )
        db.add(audit)
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or revoked device API key.",
        )

    if device.device_id != device_id:
        audit = AuditEvent(
            event_type="device_identity_mismatch",
            actor_type="device",
            actor_id=device.device_id,
            resource_type="device",
            resource_id=device_id,
            detail=(
                f"Device identity mismatch: API key for {device.device_id!r} "
                f"attempted access to {device_id!r}."
            ),
            ip_address=client_ip,
        )
        db.add(audit)
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Device identity mismatch: API key does not belong to this device.",
        )

    if not device.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Device {device.device_id!r} is disabled.",
        )

    return device
