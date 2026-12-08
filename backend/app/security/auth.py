"""
app/security/auth.py
FastAPI dependencies for authenticating doctor/clinical users via JWT.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Literal, Optional

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.security import decode_access_token
from app.database.session import get_db
from app.models.doctor import DoctorUser
from app.models.patient import Patient

# The tokenUrl must match the login endpoint path.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")


@dataclass
class AuthPrincipal:
    """Authenticated caller (either a doctor/admin or a scoped portal patient)."""

    role: Literal["admin", "patient"]
    doctor: Optional[DoctorUser] = None
    patient: Optional[Patient] = None


async def get_current_principal(
    token: Annotated[str, Depends(oauth2_scheme)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> AuthPrincipal:
    """Decode Bearer JWT into an ``AuthPrincipal`` (admin/doctor or patient)."""
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials.",
        headers={"WWW-Authenticate": "Bearer"},
    )

    payload = decode_access_token(token)
    if payload is None:
        raise credentials_exception

    role = payload.get("role", "admin")
    if role == "patient":
        patient_code: str | None = payload.get("patient_id")
        if not patient_code:
            raise credentials_exception
        res = await db.execute(
            select(Patient)
            .options(selectinload(Patient.devices))
            .where(Patient.patient_id == patient_code)
        )
        patient = res.scalar_one_or_none()
        if patient is None:
            raise credentials_exception
        if patient.is_archived:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Patient portal account is archived.",
            )
        return AuthPrincipal(role="patient", patient=patient)

    username: str | None = payload.get("sub")
    if not username:
        raise credentials_exception

    result = await db.execute(
        select(DoctorUser).where(DoctorUser.username == username)
    )
    doctor = result.scalar_one_or_none()
    if doctor is None:
        raise credentials_exception
    if not doctor.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is deactivated.",
        )
    return AuthPrincipal(role="admin", doctor=doctor)


async def get_current_active_patient(
    principal: Annotated[AuthPrincipal, Depends(get_current_principal)],
) -> Patient:
    """Require an authenticated Patient Portal session."""
    if principal.role != "patient" or principal.patient is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Patient portal session required.",
        )
    return principal.patient


def assert_patient_scope(principal: AuthPrincipal, target_identifier: str) -> None:
    """Reject a patient token requesting another patient's identifier with 403 Forbidden."""
    if principal.role != "patient":
        return
    if principal.patient is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid patient scope.",
        )
    cleaned = target_identifier.strip()
    matches_code = principal.patient.patient_id.lower() == cleaned.lower()
    matches_pk = cleaned.isdigit() and int(cleaned) == principal.patient.id
    if not (matches_code or matches_pk):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Patients may only access their own records.",
        )


async def get_current_doctor(
    token: Annotated[str, Depends(oauth2_scheme)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> DoctorUser:
    """
    Decode the JWT from the ``Authorization: Bearer …`` header and return the
    corresponding ``DoctorUser``.

    Raises ``403 Forbidden`` if the JWT belongs to a ``patient`` role, or
    ``401 Unauthorized`` if missing, malformed, or expired.
    """
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials.",
        headers={"WWW-Authenticate": "Bearer"},
    )

    payload = decode_access_token(token)
    if payload is None:
        raise credentials_exception

    if payload.get("role") == "patient":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Doctor/administrator privileges required.",
        )

    username: str | None = payload.get("sub")
    if not username:
        raise credentials_exception

    result = await db.execute(
        select(DoctorUser).where(DoctorUser.username == username)
    )
    doctor = result.scalar_one_or_none()
    if doctor is None:
        raise credentials_exception

    return doctor


async def get_current_active_doctor(
    doctor: Annotated[DoctorUser, Depends(get_current_doctor)],
) -> DoctorUser:
    """
    Extend ``get_current_doctor`` by enforcing that the account is active.

    Raises ``403 Forbidden`` for deactivated accounts.
    """
    if not doctor.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is deactivated.",
        )
    return doctor


async def require_admin(
    doctor: Annotated[DoctorUser, Depends(get_current_active_doctor)],
) -> DoctorUser:
    """
    Extend ``get_current_active_doctor`` by enforcing admin privileges.

    Raises ``403 Forbidden`` for non-admin accounts.
    """
    if not doctor.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator privileges required.",
        )
    return doctor
