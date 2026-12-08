"""
app/services/patient_service.py
Business logic for Patient entity management.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Tuple
from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.security import hash_password
from app.models.audit import AuditEvent
from app.models.device import Device
from app.models.doctor import DoctorUser
from app.models.patient import Patient
from app.models.vitals import VitalReading
from app.schemas.patient import (
    PatientCreate,
    PatientPhoneVerificationResponse,
    PatientPhoneVerifyRequest,
    PatientUpdate,
)


def _mask_phone_for_audit(phone: Optional[str]) -> str:
    if not phone:
        return "none"
    s = phone.strip()
    if len(s) <= 4:
        return "***"
    return f"{s[:3]}***{s[-3:]}"


def hash_phone_verification_code(patient_code: str, code: str) -> str:
    """Compute a constant-keyed HMAC-SHA256 digest of a phone verification OTP."""
    msg = f"{patient_code}:{code.strip()}".encode("utf-8")
    key = settings.SECRET_KEY.encode("utf-8")
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def verify_phone_verification_code(
    patient_code: str, candidate: str, stored_hash: Optional[str]
) -> bool:
    """Constant-time OTP hash check."""
    if not stored_hash or not candidate:
        return False
    expected = hash_phone_verification_code(patient_code, candidate)
    return hmac.compare_digest(expected, stored_hash)


async def _attach_latest_vitals(db: AsyncSession, patients: List[Patient]) -> None:
    """Attach the newest VitalReading per patient without N+1 queries."""
    if not patients:
        return
    pids = [p.id for p in patients]
    subq = (
        select(
            VitalReading.patient_id.label("pid"),
            func.max(VitalReading.id).label("max_id"),
        )
        .where(VitalReading.patient_id.in_(pids))
        .group_by(VitalReading.patient_id)
        .subquery()
    )
    res = await db.execute(
        select(VitalReading).join(subq, VitalReading.id == subq.c.max_id)
    )
    latest_map = {v.patient_id: v for v in res.scalars().all()}
    for p in patients:
        setattr(p, "_latest_vital", latest_map.get(p.id))


async def get_patients(
    db: AsyncSession,
    search: Optional[str] = None,
    archived: bool = False,
    skip: int = 0,
    limit: int = 100,
) -> Tuple[List[Patient], int]:
    """Retrieve paginated patients with optional text search and archive filter."""
    q = select(Patient).options(selectinload(Patient.devices))
    if not archived:
        q = q.where(Patient.is_archived.is_(False))
    if search:
        search_pattern = f"%{search}%"
        q = q.where(
            Patient.full_name.ilike(search_pattern) | Patient.patient_id.ilike(search_pattern)
        )

    # Count total matching query
    count_base = select(Patient)
    if not archived:
        count_base = count_base.where(Patient.is_archived.is_(False))
    if search:
        search_pattern = f"%{search}%"
        count_base = count_base.where(
            Patient.full_name.ilike(search_pattern) | Patient.patient_id.ilike(search_pattern)
        )
    count_q = select(func.count()).select_from(count_base.subquery())
    total_result = await db.execute(count_q)
    total = total_result.scalar_one()

    # Get page
    result = await db.execute(q.order_by(Patient.created_at.desc()).offset(skip).limit(limit))
    patients = list(result.scalars().all())
    await _attach_latest_vitals(db, patients)
    return patients, total


async def get_patient_by_pid(db: AsyncSession, patient_id: str) -> Optional[Patient]:
    """Look up a patient by their unique patient_id code (e.g. 'P001')."""
    result = await db.execute(
        select(Patient)
        .options(selectinload(Patient.devices))
        .where(Patient.patient_id == patient_id)
    )
    patient = result.scalar_one_or_none()
    if patient is not None:
        await _attach_latest_vitals(db, [patient])
    return patient


async def get_patient_by_id(db: AsyncSession, id_: int) -> Optional[Patient]:
    """Look up a patient by their integer primary key."""
    result = await db.execute(
        select(Patient).options(selectinload(Patient.devices)).where(Patient.id == id_)
    )
    patient = result.scalar_one_or_none()
    if patient is not None:
        await _attach_latest_vitals(db, [patient])
    return patient


async def create_patient(db: AsyncSession, data: PatientCreate, actor_id: str) -> Patient:
    """Create a new patient record and write an audit event."""
    pin_hash = hash_password(data.portal_pin) if data.portal_pin else None
    p = Patient(
        patient_id=data.patient_id,
        full_name=data.full_name,
        age=data.age,
        phone_number=data.phone_number,
        phone_verified=False,
        notes=data.notes,
        portal_pin_hash=pin_hash,
        is_archived=False,
    )
    db.add(p)
    audit = AuditEvent(
        event_type="patient_created",
        actor_type="doctor",
        actor_id=actor_id,
        resource_type="patient",
        resource_id=data.patient_id,
        detail=f"Created patient {data.full_name} ({data.patient_id})",
    )
    db.add(audit)
    await db.commit()
    loaded = await get_patient_by_id(db, p.id)
    assert loaded is not None
    return loaded


async def update_patient(
    db: AsyncSession, patient: Patient, data: PatientUpdate, actor_id: str
) -> Patient:
    """Update mutable fields of a patient and automatically reset phone verification on phone change."""
    update_data = data.model_dump(exclude_unset=True)
    portal_pin = update_data.pop("portal_pin", None)
    phone_changed = (
        "phone_number" in update_data
        and update_data["phone_number"] != patient.phone_number
    )

    for field, val in update_data.items():
        setattr(patient, field, val)

    changed_keys = list(update_data.keys())
    if portal_pin is not None:
        patient.portal_pin_hash = hash_password(portal_pin)
        changed_keys.append("portal_pin")

    if phone_changed:
        patient.phone_verified = False
        patient.phone_verified_at = None
        patient.phone_verified_by = None
        patient.phone_verification_method = None
        patient.phone_verification_code_hash = None
        patient.phone_verification_requested_at = None
        patient.phone_verification_expires_at = None
        db.add(
            AuditEvent(
                event_type="patient_phone_verification_reset",
                actor_type="doctor",
                actor_id=actor_id,
                resource_type="patient",
                resource_id=patient.patient_id,
                detail=(
                    f"Registered phone updated to {_mask_phone_for_audit(patient.phone_number)}; "
                    "verification reset pending re-verification."
                ),
            )
        )

    audit = AuditEvent(
        event_type="patient_updated",
        actor_type="doctor",
        actor_id=actor_id,
        resource_type="patient",
        resource_id=patient.patient_id,
        detail=f"Updated patient {patient.patient_id}: {changed_keys}",
    )
    db.add(audit)
    await db.commit()
    loaded = await get_patient_by_id(db, patient.id)
    assert loaded is not None
    return loaded


async def request_patient_phone_verification(
    db: AsyncSession, patient: Patient, doctor: DoctorUser
) -> PatientPhoneVerificationResponse:
    """
    Initiate an out-of-band 6-digit OTP verification challenge to the patient's
    registered phone number via the paired ESP32 + SIM800L GSM node (if active).
    Does not expose plaintext OTP in logs or audit records.
    """
    if patient.is_archived:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Patient {patient.patient_id!r} is archived.",
        )
    if not patient.phone_number:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Patient {patient.patient_id!r} has no registered phone_number.",
        )

    now_utc = datetime.now(timezone.utc)
    expires_at = now_utc + timedelta(minutes=15)
    otp_code = f"{secrets.randbelow(900000) + 100000}"

    patient.phone_verified = False
    patient.phone_verified_at = None
    patient.phone_verified_by = None
    patient.phone_verification_method = None
    patient.phone_verification_code_hash = hash_phone_verification_code(
        patient.patient_id, otp_code
    )
    patient.phone_verification_requested_at = now_utc
    patient.phone_verification_expires_at = expires_at

    db.add(
        AuditEvent(
            event_type="patient_phone_verification_requested",
            actor_type="doctor",
            actor_id=doctor.username,
            resource_type="patient",
            resource_id=patient.patient_id,
            detail=(
                f"Initiated SMS phone reachability verification for {patient.patient_id} "
                f"({_mask_phone_for_audit(patient.phone_number)})."
            ),
        )
    )
    await db.commit()

    # Queue challenge SMS if patient has an active ESP32 + SIM800L device
    dev_res = await db.execute(
        select(Device).where(Device.patient_id == patient.id, Device.is_active.is_(True))
    )
    active_dev = dev_res.scalars().first()
    verification_msg_uid: Optional[str] = None
    if active_dev is not None:
        from app.schemas.message import OutgoingMessageCreate
        from app.services.message_service import create_outgoing_message

        msg_pub, _ = await create_outgoing_message(
            db,
            patient,
            doctor,
            OutgoingMessageCreate(
                body=(
                    f"Health Monitor verification code: {otp_code}. "
                    f"Reply VERIFY {otp_code} from this number to confirm reachability."
                ),
                recipient_phone=patient.phone_number,
                device_id=active_dev.id,
            ),
        )
        verification_msg_uid = msg_pub.message_uid

    return PatientPhoneVerificationResponse(
        patient_id=patient.patient_id,
        phone_number=patient.phone_number,
        phone_verified=False,
        phone_verified_at=None,
        phone_verified_by=None,
        phone_verification_method=None,
        verification_message_uid=verification_msg_uid,
        expires_at=expires_at,
        advisory_note=(
            "SMS OTP challenge queued for SIM800L dispatch. Confirms phone reachability only; "
            "GSM caller ID alone is never treated as strong cryptographic authentication."
            if verification_msg_uid
            else "OTP challenge recorded without active device dispatch; pair an active ESP32 or use clinic verification."
        ),
    )


async def verify_patient_phone(
    db: AsyncSession,
    patient: Patient,
    doctor: DoctorUser,
    data: PatientPhoneVerifyRequest,
) -> PatientPhoneVerificationResponse:
    """Complete verification of a patient's registered phone number by doctor clinic check or OTP."""
    if not patient.phone_number:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Patient {patient.patient_id!r} has no registered phone_number to verify.",
        )

    now_utc = datetime.now(timezone.utc)
    if data.method == "otp_confirmed":
        if not data.verification_code:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="verification_code is required when method='otp_confirmed'.",
            )
        if not patient.phone_verification_code_hash or not patient.phone_verification_expires_at:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="No active SMS OTP challenge found. Request a verification challenge first.",
            )
        expires = patient.phone_verification_expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if now_utc > expires:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Phone verification code has expired. Request a new challenge.",
            )
        if not verify_phone_verification_code(
            patient.patient_id, data.verification_code, patient.phone_verification_code_hash
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Invalid phone verification code.",
            )

    patient.phone_verified = True
    patient.phone_verified_at = now_utc
    patient.phone_verified_by = doctor.username
    patient.phone_verification_method = data.method
    patient.phone_verification_code_hash = None
    patient.phone_verification_expires_at = None

    db.add(
        AuditEvent(
            event_type="patient_phone_verified",
            actor_type="doctor",
            actor_id=doctor.username,
            resource_type="patient",
            resource_id=patient.patient_id,
            detail=(
                f"Verified phone {_mask_phone_for_audit(patient.phone_number)} for {patient.patient_id} "
                f"via {data.method}. Caller ID remains advisory only."
            ),
        )
    )
    await db.commit()

    return PatientPhoneVerificationResponse(
        patient_id=patient.patient_id,
        phone_number=patient.phone_number,
        phone_verified=True,
        phone_verified_at=now_utc,
        phone_verified_by=doctor.username,
        phone_verification_method=data.method,
        advisory_note=(
            "Phone number marked verified for outgoing SMS routing. "
            "Incoming GSM caller ID is recorded for context only and never replaces device API-key authentication."
        ),
    )


async def unverify_patient_phone(
    db: AsyncSession, patient: Patient, doctor: DoctorUser
) -> PatientPhoneVerificationResponse:
    """Revoke phone verification status for a patient."""
    patient.phone_verified = False
    patient.phone_verified_at = None
    patient.phone_verified_by = None
    patient.phone_verification_method = None
    patient.phone_verification_code_hash = None
    patient.phone_verification_requested_at = None
    patient.phone_verification_expires_at = None

    db.add(
        AuditEvent(
            event_type="patient_phone_unverified",
            actor_type="doctor",
            actor_id=doctor.username,
            resource_type="patient",
            resource_id=patient.patient_id,
            detail=f"Phone verification revoked for patient {patient.patient_id}.",
        )
    )
    await db.commit()

    return PatientPhoneVerificationResponse(
        patient_id=patient.patient_id,
        phone_number=patient.phone_number,
        phone_verified=False,
        advisory_note="Phone verification revoked; re-verification recommended before clinical reliance.",
    )
