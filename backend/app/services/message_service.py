"""
app/services/message_service.py
Business logic for bidirectional SMS communication between doctors and patients
via registered ESP32 + SIM800L GPRS hardware devices.
"""
from __future__ import annotations

import hashlib
import logging
import random
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

from fastapi import HTTPException, status
from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.audit import AuditEvent
from app.models.device import Device
from app.models.doctor import DoctorUser
from app.models.message import (
    MessageDirection,
    MessageSegment,
    MessageStatus,
    PatientMessage,
    SegmentStatus,
)
from app.models.patient import Patient
from app.utils.phone import normalize_phone_e164, phones_match
from app.utils.sms_encoding import plan_sms_segments
from app.schemas.message import (
    DeviceDeliveryReportRequest,
    DeviceDeliveryReportResponse,
    DeviceIncomingSmsRequest,
    DeviceIncomingSmsResponse,
    DevicePendingMessagesResponse,
    DevicePendingOutgoingItem,
    DeviceResumeMessagesRequest,
    DeviceResumeMessagesResponse,
    DeviceRetrievalAckRequest,
    DeviceRetrievalAckResponse,
    DeviceSegmentResultUpdate,
    DeviceSmsResultRequest,
    DeviceSmsResultResponse,
    MessageSegmentPublic,
    OutgoingMessageCreate,
    PatientConversationSummary,
    PatientMessagePublic,
    RetryOutgoingMessageRequest,
)

logger = logging.getLogger(__name__)

# Strict ordering rank for valid forward outgoing SMS status transitions.
# FAILED is handled separately as a terminal failure from pre-delivery states.
OUTGOING_STATUS_RANK: Dict[str, int] = {
    MessageStatus.PENDING.value: 0,
    MessageStatus.PARTIAL_RETRY.value: 0,
    MessageStatus.QUEUED.value: 1,
    MessageStatus.SENT_TO_MODEM.value: 2,
    MessageStatus.NETWORK_ACCEPTED.value: 3,
    MessageStatus.DELIVERED.value: 4,
}

SEGMENT_STATUS_RANK: Dict[str, int] = {
    SegmentStatus.UNSENT.value: 0,
    SegmentStatus.MODEM_SUBMITTING.value: 1,
    SegmentStatus.NETWORK_ACCEPTED.value: 2,
    SegmentStatus.DELIVERED.value: 3,
}


def _derive_segment_metrics(msg: PatientMessage) -> dict:
    """
    Compute aggregate counters and partial-transmission indicators strictly
    from validated database segment records (never trusting client counts).
    Preserves backwards compatibility for legacy single-part records with 0 segment rows.
    """
    segs = sorted(list(msg.segments or []), key=lambda s: s.segment_index)
    if segs:
        total = max(int(msg.total_segments or 1), len(segs))
        accepted = sum(
            1
            for s in segs
            if s.state in (SegmentStatus.NETWORK_ACCEPTED.value, SegmentStatus.DELIVERED.value)
        )
        delivered = sum(
            1
            for s in segs
            if s.state == SegmentStatus.DELIVERED.value and s.delivery_confirmed
        )
        uncertain = sum(1 for s in segs if s.state == SegmentStatus.DELIVERY_UNCERTAIN.value)
        failed = sum(1 for s in segs if s.state == SegmentStatus.FAILED.value)
        any_touched_carrier = any(
            s.state
            in (
                SegmentStatus.MODEM_SUBMITTING.value,
                SegmentStatus.NETWORK_ACCEPTED.value,
                SegmentStatus.DELIVERED.value,
                SegmentStatus.DELIVERY_UNCERTAIN.value,
            )
            for s in segs
        )
        all_accepted = len(segs) == total and all(
            s.state in (SegmentStatus.NETWORK_ACCEPTED.value, SegmentStatus.DELIVERED.value)
            for s in segs
        )
        has_partial_acc = total > 1 and 0 < accepted < total
        has_partial_del = total > 1 and 0 < delivered < total
        has_partial_tx = total > 1 and (
            (any_touched_carrier and not all_accepted)
            or (delivered > 0 and failed > 0)
            or (accepted > 0 and (failed > 0 or uncertain > 0))
        )
        retry_eligible = [
            s.segment_index
            for s in segs
            if s.state in (SegmentStatus.UNSENT.value, SegmentStatus.FAILED.value)
        ]
        uncertain_list = [
            s.segment_index
            for s in segs
            if s.state == SegmentStatus.DELIVERY_UNCERTAIN.value
        ]
        return {
            "segments": segs,
            "total_segments": total,
            "segments_accepted": accepted,
            "segments_delivered": delivered,
            "segments_uncertain": uncertain,
            "segments_failed": failed,
            "has_partial_acceptance": has_partial_acc,
            "has_partial_delivery": has_partial_del,
            "has_partial_transmission": has_partial_tx,
            "retry_eligible_segments": retry_eligible,
            "uncertain_segments": uncertain_list,
        }

    # Legacy single-part row (pre-003 migration or 0-segment rows)
    total = int(msg.total_segments or 1)
    accepted = (
        1
        if msg.status in (MessageStatus.NETWORK_ACCEPTED.value, MessageStatus.DELIVERED.value)
        else 0
    )
    delivered = (
        1
        if (msg.status == MessageStatus.DELIVERED.value and msg.delivery_confirmed)
        else 0
    )
    uncertain = 1 if msg.status == MessageStatus.DELIVERY_UNCERTAIN.value else 0
    failed = 1 if msg.status == MessageStatus.FAILED.value else 0
    return {
        "segments": [],
        "total_segments": total,
        "segments_accepted": accepted,
        "segments_delivered": delivered,
        "segments_uncertain": uncertain,
        "segments_failed": failed,
        "has_partial_acceptance": False,
        "has_partial_delivery": False,
        "has_partial_transmission": False,
        "retry_eligible_segments": (
            [1]
            if msg.status
            in (MessageStatus.PENDING.value, MessageStatus.PARTIAL_RETRY.value, MessageStatus.FAILED.value, MessageStatus.QUEUED.value)
            else []
        ),
        "uncertain_segments": [1] if uncertain else [],
    }


def _sync_parent_counters_from_segments(msg: PatientMessage) -> dict:
    """Recompute cached DB counters and sms_reference list strictly from validated segments."""
    metrics = _derive_segment_metrics(msg)
    if metrics["segments"]:
        msg.segments_accepted = metrics["segments_accepted"]
        msg.segments_delivered = metrics["segments_delivered"]
        refs = [
            s.sms_reference.strip()
            for s in metrics["segments"]
            if s.sms_reference and s.sms_reference.strip()
        ]
        if refs:
            joined = ",".join(dict.fromkeys(refs))
            msg.sms_reference = joined[:128]
        else:
            msg.sms_reference = None
    return metrics


def _to_segment_public(seg: MessageSegment) -> MessageSegmentPublic:
    return MessageSegmentPublic(
        id=seg.id,
        segment_index=seg.segment_index,
        total_segments=seg.total_segments,
        encoding=seg.encoding,
        concat_ref=seg.concat_ref,
        state=seg.state,
        sms_reference=seg.sms_reference,
        delivery_confirmed=seg.delivery_confirmed,
        cds_status_code=seg.cds_status_code,
        cds_raw_timestamp=seg.cds_raw_timestamp,
        retry_count=seg.retry_count,
        error_code=seg.error_code,
        error_message=seg.error_message,
        submitted_at=seg.submitted_at,
        accepted_at=seg.accepted_at,
        delivered_at=seg.delivered_at,
        failed_at=seg.failed_at,
    )


def _mask_phone(phone: Optional[str]) -> str:
    """Return a privacy-safe masked representation of a phone number for audit logs."""
    if not phone:
        return "none"
    cleaned = phone.strip()
    if len(cleaned) <= 4:
        return "***"
    return f"{cleaned[:3]}***{cleaned[-3:]}"


def _extract_verification_otp(body: str) -> Optional[str]:
    """Match 'VERIFY 123456' or a standalone 6-digit verification code in incoming SMS."""
    stripped = body.strip()
    m = re.match(r"^(?:VERIFY\s+)?([0-9]{6})\b", stripped, flags=re.IGNORECASE)
    return m.group(1) if m else None


def _compute_caller_id_trust(
    msg: PatientMessage,
) -> Tuple[bool, Optional[str], Optional[str]]:
    """
    Compute non-deceptive trust metadata for messages.
    GSM Caller ID is recorded for clinical visibility but is NEVER treated as strong authentication.
    """
    patient_verified = bool(msg.patient.phone_verified) if msg.patient else False
    if msg.direction == MessageDirection.INCOMING.value:
        if msg.sender_phone_matches_patient is True and patient_verified:
            return (
                True,
                "device_and_verified_phone_match",
                "Authenticated via X-Device-API-Key; GSM caller ID matches verified patient phone (advisory only — caller ID alone is not strong auth).",
            )
        if msg.sender_phone_matches_patient is True:
            return (
                False,
                "device_verified_caller_id_unverified_phone",
                "Authenticated via X-Device-API-Key; caller ID matches an UNVERIFIED patient phone. Verify phone via clinic check or SMS OTP.",
            )
        if msg.sender_phone_matches_patient is False:
            return (
                patient_verified,
                "caller_id_mismatch_advisory_only",
                "Warning: Incoming SMS caller ID does NOT match patient's registered phone. Do not rely on caller ID alone.",
            )
        return (
            patient_verified,
            "no_registered_phone",
            "Patient has no registered phone number to compare caller ID against. Authenticated via device binding only.",
        )

    if patient_verified:
        return (
            True,
            "verified_recipient_phone",
            "Target recipient is a clinic/OTP-verified patient phone number.",
        )
    return (
        False,
        "unverified_recipient_phone",
        "Patient phone number is not yet verified.",
    )


def _to_public_message(msg: PatientMessage) -> PatientMessagePublic:
    """Convert PatientMessage ORM instance into PatientMessagePublic schema."""
    patient_verified, trust_level, advisory = _compute_caller_id_trust(msg)
    metrics = _derive_segment_metrics(msg)
    return PatientMessagePublic(
        id=msg.id,
        message_uid=msg.message_uid,
        patient_id=msg.patient_id,
        patient_code=msg.patient.patient_id if msg.patient else None,
        patient_name=msg.patient.full_name if msg.patient else None,
        device_id=msg.device_id,
        device_code=msg.device.device_id if msg.device else None,
        doctor_id=msg.doctor_id,
        doctor_name=(
            (msg.doctor.full_name or msg.doctor.username) if msg.doctor else None
        ),
        reviewed_by_doctor_id=msg.reviewed_by_doctor_id,
        reviewed_by_doctor_name=(
            (msg.reviewed_by_doctor.full_name or msg.reviewed_by_doctor.username)
            if msg.reviewed_by_doctor
            else None
        ),
        direction=msg.direction,  # type: ignore[arg-type]
        body=msg.body,
        sender_name=msg.sender_name,
        sender_phone=msg.sender_phone,
        raw_sender_phone=msg.raw_sender_phone,
        recipient_name=msg.recipient_name,
        recipient_phone=msg.recipient_phone,
        status=msg.status,
        sms_reference=msg.sms_reference,
        sms_encoding=msg.sms_encoding,
        concat_ref=msg.concat_ref,
        total_segments=metrics["total_segments"],
        segments_accepted=metrics["segments_accepted"],
        segments_delivered=metrics["segments_delivered"],
        segments_uncertain=metrics["segments_uncertain"],
        segments_failed=metrics["segments_failed"],
        has_partial_acceptance=metrics["has_partial_acceptance"],
        has_partial_delivery=metrics["has_partial_delivery"],
        has_partial_transmission=metrics["has_partial_transmission"],
        retry_eligible_segments=metrics["retry_eligible_segments"],
        uncertain_segments=metrics["uncertain_segments"],
        segments=[_to_segment_public(s) for s in metrics["segments"]],
        delivery_confirmed=msg.delivery_confirmed,
        device_acknowledged=msg.device_acknowledged,
        retry_count=msg.retry_count,
        lease_expires_at=msg.lease_expires_at,
        lease_token=msg.lease_token,
        error_code=msg.error_code,
        error_message=msg.error_message,
        external_message_id=msg.external_message_id,
        sender_phone_matches_patient=msg.sender_phone_matches_patient,
        patient_phone_verified=patient_verified,
        sender_trust_level=trust_level,
        caller_id_advisory=advisory,
        created_at=msg.created_at,
        updated_at=msg.updated_at,
        retrieved_at=msg.retrieved_at,
        device_acknowledged_at=msg.device_acknowledged_at,
        sent_to_modem_at=msg.sent_to_modem_at,
        network_accepted_at=msg.network_accepted_at,
        delivered_at=msg.delivered_at,
        failed_at=msg.failed_at,
        received_at=msg.received_at,
        reviewed_at=msg.reviewed_at,
    )


async def resolve_patient_by_identifier(
    db: AsyncSession, patient_identifier: str
) -> Patient:
    """Resolve Patient by clinical patient_id code (e.g. 'P001') or numeric database PK."""
    stmt = (
        select(Patient)
        .options(selectinload(Patient.devices))
        .where(Patient.patient_id == patient_identifier)
    )
    res = await db.execute(stmt)
    patient = res.scalar_one_or_none()
    if patient is None and patient_identifier.isdigit():
        res = await db.execute(
            select(Patient)
            .options(selectinload(Patient.devices))
            .where(Patient.id == int(patient_identifier))
        )
        patient = res.scalar_one_or_none()

    if patient is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Patient {patient_identifier!r} not found.",
        )
    return patient


async def _find_message_by_ref(
    db: AsyncSession, message_ref: str
) -> Optional[PatientMessage]:
    """Fetch PatientMessage by unique message_uid (preferred) or numeric database PK."""
    stmt = (
        select(PatientMessage)
        .options(
            selectinload(PatientMessage.patient),
            selectinload(PatientMessage.device),
            selectinload(PatientMessage.doctor),
            selectinload(PatientMessage.reviewed_by_doctor),
            selectinload(PatientMessage.segments),
        )
    )
    res = await db.execute(stmt.where(PatientMessage.message_uid == message_ref))
    msg = res.scalar_one_or_none()
    if msg is None and message_ref.isdigit():
        res = await db.execute(stmt.where(PatientMessage.id == int(message_ref)))
        msg = res.scalar_one_or_none()
    return msg


async def validate_device_patient_binding(
    db: AsyncSession,
    device: Device,
    supplied_patient_code: Optional[str] = None,
) -> Patient:
    """
    Strictly validate that the authenticated device has a valid registered patient
    relationship. Never trusts a device-supplied patient_id to reassign or look up
    arbitrary patients.
    """
    if device.patient_id is None:
        audit = AuditEvent(
            event_type="sms_rejected_unassigned_device",
            actor_type="device",
            actor_id=device.device_id,
            resource_type="device",
            resource_id=device.device_id,
            detail=f"Device {device.device_id!r} attempted SMS operation without an assigned patient.",
        )
        db.add(audit)
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Device {device.device_id!r} is not assigned to any registered patient.",
        )

    res = await db.execute(select(Patient).where(Patient.id == device.patient_id))
    patient = res.scalar_one_or_none()

    if patient is None or patient.is_archived:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Assigned patient record is missing or archived.",
        )

    if supplied_patient_code is not None:
        if supplied_patient_code.strip() != patient.patient_id:
            audit = AuditEvent(
                event_type="patient_device_mismatch",
                actor_type="device",
                actor_id=device.device_id,
                resource_type="patient",
                resource_id=patient.patient_id,
                detail=(
                    f"Rejected SMS operation: device {device.device_id!r} is bound to "
                    f"{patient.patient_id!r}, not supplied {supplied_patient_code!r}."
                ),
            )
            db.add(audit)
            await db.commit()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Patient-device relationship mismatch: device {device.device_id!r} "
                    f"is registered to patient {patient.patient_id!r}."
                ),
            )

    return patient


# ===========================================================================
# CAPABILITY F: Doctor Sends Outgoing SMS Message to a Patient
# ===========================================================================

async def create_outgoing_message(
    db: AsyncSession,
    patient: Patient,
    doctor: DoctorUser,
    data: OutgoingMessageCreate,
) -> Tuple[PatientMessagePublic, bool]:
    """
    Queue an outgoing SMS message authored by a doctor for pickup by the patient's
    registered ESP32 + SIM800L edge unit.

    Returns (message_public, is_idempotent_replay).
    """
    if patient.is_archived:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Patient {patient.patient_id!r} is archived and cannot receive new messages.",
        )

    recipient_phone = normalize_phone_e164(
        data.recipient_phone or patient.phone_number, strict=False
    )
    if not recipient_phone:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Patient {patient.patient_id!r} has no registered phone_number. "
                "Update the patient's phone number or provide recipient_phone."
            ),
        )

    # Idempotency check if client supplies an idempotency_key
    if data.idempotency_key:
        res = await db.execute(
            select(PatientMessage)
            .where(
                PatientMessage.patient_id == patient.id,
                PatientMessage.direction == MessageDirection.OUTGOING.value,
                PatientMessage.idempotency_key == data.idempotency_key,
            )
            .options(
                selectinload(PatientMessage.patient),
                selectinload(PatientMessage.device),
                selectinload(PatientMessage.doctor),
                selectinload(PatientMessage.reviewed_by_doctor),
            )
        )
        existing = res.scalar_one_or_none()
        if existing is not None:
            if existing.body == data.body and existing.recipient_phone == recipient_phone:
                logger.info(
                    "Idempotent outgoing SMS replay suppressed duplicate creation: uid=%s patient=%s",
                    existing.message_uid,
                    patient.patient_id,
                )
                return _to_public_message(existing), True
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Duplicate idempotency_key used with different message payload.",
            )

    # Resolve target active device bound to this patient
    target_device: Optional[Device] = None
    if data.device_id is not None:
        dev_res = await db.execute(select(Device).where(Device.id == data.device_id))
        target_device = dev_res.scalar_one_or_none()
        if target_device is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Target device ID {data.device_id} not found.",
            )
        if target_device.patient_id != patient.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Specified device is not assigned to this patient.",
            )
        if not target_device.is_active:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Device {target_device.device_id!r} is disabled/inactive.",
            )
    else:
        dev_res = await db.execute(
            select(Device)
            .where(Device.patient_id == patient.id, Device.is_active.is_(True))
            .order_by(Device.last_seen.desc().nullslast(), Device.id.desc())
        )
        target_device = dev_res.scalars().first()

    if target_device is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Patient {patient.patient_id!r} has no active ESP32 + SIM800L device assigned. "
                "Assign an active device before queuing an SMS."
            ),
        )

    encoding_plan = plan_sms_segments(data.body)
    concat_ref = random.randint(1, 255) if encoding_plan.total_segments > 1 else None

    message_uid = f"msg_{uuid.uuid4().hex[:16]}"
    msg = PatientMessage(
        message_uid=message_uid,
        patient_id=patient.id,
        device_id=target_device.id,
        doctor_id=doctor.id,
        direction=MessageDirection.OUTGOING.value,
        body=data.body,
        sender_name=doctor.full_name or doctor.username,
        sender_phone=normalize_phone_e164(target_device.sim_phone_number, strict=False),
        recipient_name=patient.full_name,
        recipient_phone=recipient_phone,
        status=MessageStatus.PENDING.value,
        sms_encoding=encoding_plan.encoding,
        concat_ref=concat_ref,
        total_segments=encoding_plan.total_segments,
        segments_accepted=0,
        segments_delivered=0,
        delivery_confirmed=False,
        device_acknowledged=False,
        retry_count=0,
        idempotency_key=data.idempotency_key,
    )

    try:
        db.add(msg)
        await db.flush()

        for idx in range(1, encoding_plan.total_segments + 1):
            db.add(
                MessageSegment(
                    message_id=msg.id,
                    segment_index=idx,
                    total_segments=encoding_plan.total_segments,
                    encoding=encoding_plan.encoding,
                    concat_ref=concat_ref,
                    state=SegmentStatus.UNSENT.value,
                )
            )

        audit = AuditEvent(
            event_type="sms_outgoing_queued",
            actor_type="doctor",
            actor_id=doctor.username,
            resource_type="patient_message",
            resource_id=message_uid,
            detail=(
                f"Doctor queued outgoing SMS {message_uid} for patient {patient.patient_id} "
                f"via device {target_device.device_id} (to {_mask_phone(recipient_phone)}, "
                f"{encoding_plan.encoding}, {encoding_plan.total_segments} segment(s))."
            ),
        )
        db.add(audit)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        if data.idempotency_key:
            res = await db.execute(
                select(PatientMessage)
                .where(
                    PatientMessage.patient_id == patient.id,
                    PatientMessage.direction == MessageDirection.OUTGOING.value,
                    PatientMessage.idempotency_key == data.idempotency_key,
                )
                .options(
                    selectinload(PatientMessage.patient),
                    selectinload(PatientMessage.device),
                    selectinload(PatientMessage.doctor),
                    selectinload(PatientMessage.reviewed_by_doctor),
                    selectinload(PatientMessage.segments),
                )
            )
            existing = res.scalar_one_or_none()
            if existing is not None:
                return _to_public_message(existing), True
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Duplicate outgoing message conflict.",
        )

    loaded = await _find_message_by_ref(db, message_uid)
    assert loaded is not None
    logger.info(
        "Queued outgoing SMS uid=%s patient=%s device=%s enc=%s parts=%d",
        message_uid,
        patient.patient_id,
        target_device.device_id,
        encoding_plan.encoding,
        encoding_plan.total_segments,
    )
    return _to_public_message(loaded), False


# ===========================================================================
# CAPABILITY A: Device Retrieves Pending Outgoing Messages
# ===========================================================================

async def get_pending_outgoing_for_device(
    db: AsyncSession,
    device: Device,
    limit: int = 10,
) -> DevicePendingMessagesResponse:
    """
    Return unacknowledged PENDING or PARTIAL_RETRY outgoing SMS messages bound to
    this authenticated device and its assigned patient. Includes retry_segment_indices
    and concat_ref so ESP32 transmits only remaining eligible parts.
    """
    patient = await validate_device_patient_binding(db, device)
    now_utc = datetime.now(timezone.utc)

    stmt = (
        select(PatientMessage)
        .options(selectinload(PatientMessage.segments))
        .where(
            PatientMessage.device_id == device.id,
            PatientMessage.patient_id == patient.id,
            PatientMessage.direction == MessageDirection.OUTGOING.value,
            PatientMessage.status.in_(
                [MessageStatus.PENDING.value, MessageStatus.PARTIAL_RETRY.value]
            ),
            PatientMessage.device_acknowledged.is_(False),
        )
        .order_by(PatientMessage.created_at.asc(), PatientMessage.id.asc())
        .limit(limit)
    )
    res = await db.execute(stmt)
    rows = list(res.scalars().all())

    items: List[DevicePendingOutgoingItem] = []
    for m in rows:
        if m.retrieved_at is None:
            m.retrieved_at = now_utc
        metrics = _derive_segment_metrics(m)
        items.append(
            DevicePendingOutgoingItem(
                id=m.id,
                message_uid=m.message_uid,
                patient_id=patient.patient_id,
                recipient_phone=normalize_phone_e164(
                    m.recipient_phone or patient.phone_number, strict=False
                )
                or "",
                body=m.body,
                status=m.status,
                created_at=m.created_at,
                sms_encoding=m.sms_encoding,
                concat_ref=m.concat_ref,
                total_segments=metrics["total_segments"],
                retry_segment_indices=metrics["retry_eligible_segments"],
                segments=[_to_segment_public(s) for s in metrics["segments"]],
            )
        )

    device.last_seen = now_utc
    await db.commit()

    return DevicePendingMessagesResponse(
        device_id=device.device_id,
        patient_id=patient.patient_id,
        count=len(items),
        messages=items,
    )


def _as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _compute_incoming_metadata_fingerprint(
    device_code: str,
    sender_phone: str,
    received_at: datetime,
    body: str,
    raw_modem_timestamp: Optional[str] = None,
    service_center: Optional[str] = None,
    multipart_ref: Optional[str] = None,
) -> str:
    """
    Build a composite SHA-256 fingerprint from all available stable modem metadata
    (device ID + normalized sender + raw/parsed SMSC timestamp + service center + UDH ref + body digest).
    Note: Standard GSM SMS-DELIVER PDUs do not expose a universally unique message UUID;
    see docs for scope and limits of modem-side deduplication.
    """
    ts_utc = _as_utc(received_at) or datetime.now(timezone.utc)
    ts_part = raw_modem_timestamp.strip() if raw_modem_timestamp else str(int(ts_utc.timestamp()))
    canonical = (
        f"{device_code.strip()}|{sender_phone.strip()}|{ts_part}|"
        f"{(service_center or '').strip()}|{(multipart_ref or '').strip()}|{body.strip()}"
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _is_superseded_lease_token(msg: PatientMessage) -> bool:
    return bool(msg.lease_token and msg.lease_token.startswith("lease_rec_"))


async def _enforce_active_lease_token(
    db: AsyncSession,
    device: Device,
    msg: PatientMessage,
    provided_token: Optional[str],
    *,
    allow_missing_when_unresumed_ack: bool = False,
) -> None:
    """
    Validate lease_token strictly across device status and acknowledgement retries.
    Rejects stale, superseded, or missing tokens (HTTP 409) with audit logging.
    """
    expected = msg.lease_token
    cleaned_provided = provided_token.strip() if provided_token else None

    if expected is None:
        if cleaned_provided is not None:
            db.add(
                AuditEvent(
                    event_type="sms_rejected_stale_lease_token",
                    actor_type="device",
                    actor_id=device.device_id,
                    resource_type="patient_message",
                    resource_id=msg.message_uid,
                    detail=f"Rejected unexpected lease_token for non-leased message {msg.message_uid}.",
                )
            )
            await db.commit()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Stale or invalid lease_token supplied for message without active lease.",
            )
        return

    # If client passed no token: only allowed on initial pre-resume lost-ACK replay
    if cleaned_provided is None:
        if (
            allow_missing_when_unresumed_ack
            and not _is_superseded_lease_token(msg)
            and msg.status == MessageStatus.QUEUED.value
        ):
            return
        db.add(
            AuditEvent(
                event_type="sms_rejected_missing_lease_token",
                actor_type="device",
                actor_id=device.device_id,
                resource_type="patient_message",
                resource_id=msg.message_uid,
                detail=f"Rejected device operation on {msg.message_uid}: active lease_token required.",
            )
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Active lease_token is required for this leased/recovered message.",
        )

    if cleaned_provided != expected:
        db.add(
            AuditEvent(
                event_type="sms_rejected_stale_lease_token",
                actor_type="device",
                actor_id=device.device_id,
                resource_type="patient_message",
                resource_id=msg.message_uid,
                detail=f"Rejected stale/superseded lease_token on {msg.message_uid}.",
            )
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Stale or superseded lease_token; persist latest token from /acknowledge or /resume.",
        )


# ===========================================================================
# CAPABILITY B: Device Acknowledges Message Retrieval
# ===========================================================================

async def acknowledge_message_retrieval(
    db: AsyncSession,
    device: Device,
    message_ref: str,
    ack_options: Optional[DeviceRetrievalAckRequest] = None,
) -> DeviceRetrievalAckResponse:
    """
    Idempotently mark an outgoing message as retrieved & durably queued in ESP32 NVS
    (PENDING -> QUEUED, device_acknowledged=True, bounded lease).
    ESP32 must persist complete message details and verify NVS write before invoking this.
    """
    if ack_options is not None and not ack_options.local_persisted_verified:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Durable outbox rule violated: ESP32 must write complete outgoing message "
                "to NVS and verify readback (local_persisted_verified=true) before acknowledging."
            ),
        )

    patient = await validate_device_patient_binding(db, device)
    msg = await _find_message_by_ref(db, message_ref)
    if msg is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Message {message_ref!r} not found.",
        )

    if msg.device_id != device.id or msg.patient_id != patient.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Message does not belong to this authenticated device/patient binding.",
        )

    if msg.direction != MessageDirection.OUTGOING.value:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Only OUTGOING messages can undergo retrieval acknowledgement.",
        )

    now_utc = datetime.now(timezone.utc)
    lease_seconds = ack_options.lease_seconds if ack_options else 300
    device.last_seen = now_utc

    # Idempotent replay handling (e.g. lost HTTP response on earlier /acknowledge),
    # strictly rejecting any stale/superseded lease_token.
    if msg.device_acknowledged or msg.status not in (
        MessageStatus.PENDING.value,
        MessageStatus.PARTIAL_RETRY.value,
    ):
        await _enforce_active_lease_token(
            db,
            device,
            msg,
            ack_options.lease_token if ack_options else None,
            allow_missing_when_unresumed_ack=True,
        )
        if msg.status == MessageStatus.QUEUED.value:
            lease_exp = _as_utc(msg.lease_expires_at)
            if lease_exp is None or lease_exp <= now_utc:
                msg.lease_expires_at = now_utc + timedelta(seconds=lease_seconds)
                msg.lease_token = msg.lease_token or f"lease_init_{uuid.uuid4().hex[:16]}"
                db.add(
                    AuditEvent(
                        event_type="sms_ack_lease_refreshed",
                        actor_type="device",
                        actor_id=device.device_id,
                        resource_type="patient_message",
                        resource_id=msg.message_uid,
                        detail=(
                            f"Device {device.device_id} replayed /acknowledge on unresumed "
                            f"expired QUEUED message {msg.message_uid}; granted fresh lease window."
                        ),
                    )
                )
        await db.commit()
        return DeviceRetrievalAckResponse(
            status="already_acknowledged",
            message_uid=msg.message_uid,
            message_id=msg.id,
            delivery_status=msg.status,
            device_acknowledged=True,
            device_acknowledged_at=msg.device_acknowledged_at or now_utc,
            lease_expires_at=msg.lease_expires_at,
            lease_token=msg.lease_token,
        )

    lease_expires = now_utc + timedelta(seconds=lease_seconds)
    lease_tok = f"lease_init_{uuid.uuid4().hex[:16]}"

    msg.status = MessageStatus.QUEUED.value
    msg.device_acknowledged = True
    msg.device_acknowledged_at = now_utc
    msg.lease_expires_at = lease_expires
    msg.lease_token = lease_tok
    if msg.retrieved_at is None:
        msg.retrieved_at = now_utc

    audit = AuditEvent(
        event_type="sms_device_retrieval_acked",
        actor_type="device",
        actor_id=device.device_id,
        resource_type="patient_message",
        resource_id=msg.message_uid,
        detail=(
            f"Device {device.device_id} verified local persistence and acknowledged SMS "
            f"{msg.message_uid} (lease {lease_seconds}s)."
        ),
    )
    db.add(audit)
    await db.commit()

    return DeviceRetrievalAckResponse(
        status="acknowledged",
        message_uid=msg.message_uid,
        message_id=msg.id,
        delivery_status=msg.status,
        device_acknowledged=True,
        device_acknowledged_at=now_utc,
        lease_expires_at=lease_expires,
        lease_token=lease_tok,
    )


async def resume_queued_messages_for_device(
    db: AsyncSession,
    device: Device,
    data: DeviceResumeMessagesRequest,
) -> DeviceResumeMessagesResponse:
    """
    Safe recovery endpoint called after ESP32 restart or cellular reconnect so messages
    in QUEUED never become permanently stranded.

    Issues a fresh 'lease_rec_<hex>' token for each recovered message, permanently
    invalidating any prior lease token. Rejects superseded tokens on subsequent calls.
    """
    patient = await validate_device_patient_binding(db, device)
    now_utc = datetime.now(timezone.utc)
    device.last_seen = now_utc

    q = (
        select(PatientMessage)
        .options(selectinload(PatientMessage.segments))
        .where(
            PatientMessage.device_id == device.id,
            PatientMessage.patient_id == patient.id,
            PatientMessage.direction == MessageDirection.OUTGOING.value,
            PatientMessage.status == MessageStatus.QUEUED.value,
        )
        .order_by(PatientMessage.created_at.asc(), PatientMessage.id.asc())
    )
    queued_rows = list((await db.execute(q)).scalars().all())
    local_uid_set = {u.strip() for u in data.local_message_uids if u and u.strip()}
    submitting_uid_set = {u.strip() for u in data.modem_submitting_uids if u and u.strip()}

    resumed_items: List[DevicePendingOutgoingItem] = []
    resumed_uids: List[str] = []
    protected_submitting_uids: List[str] = []
    for m in queued_rows:
        if m.message_uid in submitting_uid_set:
            # Local NVS already persisted MODEM_SUBMITTING before SENT_TO_MODEM reached server.
            # Never return in resumed_items, never rotate lease_token, and promote QUEUED -> SENT_TO_MODEM
            # so subsequent /resume calls cannot reclaim an expired lease for duplicate SMS transmission.
            m.status = MessageStatus.SENT_TO_MODEM.value
            m.sent_to_modem_at = m.sent_to_modem_at or now_utc
            m.lease_token = m.lease_token or f"lease_init_{uuid.uuid4().hex[:16]}"
            protected_submitting_uids.append(m.message_uid)
            continue

        lease_exp = _as_utc(m.lease_expires_at)
        is_lease_expired = lease_exp is None or lease_exp <= now_utc
        if (m.message_uid in local_uid_set) or (data.include_expired_leases and is_lease_expired):
            new_expiry = now_utc + timedelta(seconds=data.lease_seconds)
            new_tok = f"lease_rec_{uuid.uuid4().hex[:16]}"
            m.lease_expires_at = new_expiry
            m.lease_token = new_tok
            resumed_uids.append(m.message_uid)
            metrics = _derive_segment_metrics(m)
            resumed_items.append(
                DevicePendingOutgoingItem(
                    id=m.id,
                    message_uid=m.message_uid,
                    patient_id=patient.patient_id,
                    recipient_phone=normalize_phone_e164(
                        m.recipient_phone or patient.phone_number, strict=False
                    )
                    or "",
                    body=m.body,
                    status=m.status,
                    created_at=m.created_at,
                    lease_expires_at=new_expiry,
                    lease_token=new_tok,
                    sms_encoding=m.sms_encoding,
                    concat_ref=m.concat_ref,
                    total_segments=metrics["total_segments"],
                    retry_segment_indices=metrics["retry_eligible_segments"],
                    segments=[_to_segment_public(s) for s in metrics["segments"]],
                )
            )

    if protected_submitting_uids:
        await db.flush()

    in_flight_res = await db.execute(
        select(PatientMessage.message_uid)
        .where(
            PatientMessage.device_id == device.id,
            PatientMessage.patient_id == patient.id,
            PatientMessage.direction == MessageDirection.OUTGOING.value,
            PatientMessage.status == MessageStatus.SENT_TO_MODEM.value,
        )
        .order_by(PatientMessage.created_at.asc(), PatientMessage.id.asc())
    )
    non_resendable = list(dict.fromkeys([*list(in_flight_res.scalars().all()), *protected_submitting_uids]))

    if resumed_uids:
        db.add(
            AuditEvent(
                event_type="sms_queued_lease_resumed",
                actor_type="device",
                actor_id=device.device_id,
                resource_type="device",
                resource_id=device.device_id,
                detail=(
                    f"Device {device.device_id} recovered {len(resumed_uids)} QUEUED "
                    f"message(s) with fresh lease token(s): {', '.join(resumed_uids)}"
                ),
            )
        )

    if protected_submitting_uids:
        db.add(
            AuditEvent(
                event_type="sms_resume_excluded_modem_submitting",
                actor_type="device",
                actor_id=device.device_id,
                resource_type="device",
                resource_id=device.device_id,
                detail=(
                    f"Device {device.device_id} reported MODEM_SUBMITTING message(s) "
                    f"({', '.join(protected_submitting_uids)}); excluded from resumed_items, "
                    "preserved active lease token(s), and marked SENT_TO_MODEM pending DELIVERY_UNCERTAIN."
                ),
            )
        )

    await db.commit()
    return DeviceResumeMessagesResponse(
        device_id=device.device_id,
        patient_id=patient.patient_id,
        count=len(resumed_items),
        messages=resumed_items,
        non_resendable_in_flight_uids=non_resendable,
    )


# ===========================================================================
# CAPABILITY C: Device Reports SMS Transmission Results & +CDS Correlation
# ===========================================================================

def _parse_gsm_scts(raw_ts: Optional[str]) -> Optional[datetime]:
    """Parse GSM 03.40 SMSC timestamp ('yy/MM/dd,hh:mm:ss+zz' where zz is quarter-hours)."""
    if not raw_ts:
        return None
    m = re.match(
        r"^(\d{2})/(\d{2})/(\d{2}),(\d{2}):(\d{2}):(\d{2})([+-]\d{2})$",
        raw_ts.strip().strip('"'),
    )
    if not m:
        return None
    yy, mo, dd, hh, mi, ss, qh = m.groups()
    try:
        offset_minutes = int(qh) * 15
        tz = timezone(timedelta(minutes=offset_minutes))
        dt = datetime(2000 + int(yy), int(mo), int(dd), int(hh), int(mi), int(ss), tzinfo=tz)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _apply_segment_update_validated(
    db: AsyncSession,
    msg: PatientMessage,
    upd: DeviceSegmentResultUpdate,
    now_utc: datetime,
) -> MessageSegment:
    """
    Validate and idempotently apply a single segment state transition.
    Prevents MR collisions, premature DELIVERED without +CDS, and backward regressions.
    """
    msg_total = int(msg.total_segments or 1)
    if upd.total_segments is not None and upd.total_segments != msg_total:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Segment total mismatch for {msg.message_uid}: expected {msg_total}, "
                f"got {upd.total_segments}."
            ),
        )
    if upd.segment_index < 1 or upd.segment_index > msg_total:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Segment index {upd.segment_index} out of range 1..{msg_total}.",
        )
    if upd.concat_ref is not None and msg.concat_ref is not None and upd.concat_ref != msg.concat_ref:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Concatenation reference mismatch on {msg.message_uid}: expected {msg.concat_ref}, "
                f"got {upd.concat_ref}."
            ),
        )

    target_state = upd.state
    if target_state == SegmentStatus.DELIVERED.value:
        if not upd.delivery_confirmed:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Cannot mark segment DELIVERED without delivery_confirmed=true (+CDS report).",
            )
        if upd.cds_status_code is not None and upd.cds_status_code != 0:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"Cannot mark segment {upd.segment_index} DELIVERED with non-zero +CDS "
                    f"status code {upd.cds_status_code}."
                ),
            )

    cleaned_mr = upd.sms_reference.strip() if upd.sms_reference else None
    seg = next((s for s in (msg.segments or []) if s.segment_index == upd.segment_index), None)
    if seg is None:
        seg = MessageSegment(
            message_id=msg.id,
            segment_index=upd.segment_index,
            total_segments=msg_total,
            encoding=upd.encoding or msg.sms_encoding or "GSM7",
            concat_ref=msg.concat_ref if msg.concat_ref is not None else upd.concat_ref,
            state=SegmentStatus.UNSENT.value,
        )
        db.add(seg)
        msg.segments.append(seg)

    # Check immutable MR conflict before idempotency check
    if cleaned_mr and seg.sms_reference and seg.sms_reference != cleaned_mr:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Segment {seg.segment_index} of {msg.message_uid} already recorded SMSC MR "
                f"{seg.sms_reference!r}; conflicting MR {cleaned_mr!r} rejected."
            ),
        )

    # Idempotent replay on identical segment state
    if seg.state == target_state:
        if cleaned_mr and not seg.sms_reference:
            seg.sms_reference = cleaned_mr
        if upd.cds_raw_timestamp and not seg.cds_raw_timestamp:
            seg.cds_raw_timestamp = upd.cds_raw_timestamp
        if upd.cds_status_code is not None and seg.cds_status_code is None:
            seg.cds_status_code = upd.cds_status_code
        return seg

    if seg.state == SegmentStatus.DELIVERED.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Segment {seg.segment_index} is already DELIVERED and immutable.",
        )

    if seg.state == SegmentStatus.DELIVERY_UNCERTAIN.value and target_state not in (
        SegmentStatus.NETWORK_ACCEPTED.value,
        SegmentStatus.DELIVERED.value,
        SegmentStatus.FAILED.value,
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Segment {seg.segment_index} is DELIVERY_UNCERTAIN and cannot revert to "
                f"{target_state!r} without explicit doctor retry."
            ),
        )

    if target_state == SegmentStatus.DELIVERY_UNCERTAIN.value:
        cur_rank = SEGMENT_STATUS_RANK.get(seg.state, -1)
        if cur_rank >= SEGMENT_STATUS_RANK[SegmentStatus.NETWORK_ACCEPTED.value]:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Segment {seg.segment_index} already reached {seg.state!r} and cannot "
                    "downgrade to DELIVERY_UNCERTAIN."
                ),
            )
    elif target_state != SegmentStatus.FAILED.value:
        cur_rank = SEGMENT_STATUS_RANK.get(seg.state, -1)
        tgt_rank = SEGMENT_STATUS_RANK.get(target_state, -1)
        if cur_rank == -1 or tgt_rank < cur_rank:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Invalid backward segment transition from {seg.state!r} to {target_state!r} "
                    f"on segment {seg.segment_index}."
                ),
            )

    seg.state = target_state
    if cleaned_mr:
        seg.sms_reference = cleaned_mr
    if upd.cds_status_code is not None:
        seg.cds_status_code = upd.cds_status_code
    if upd.cds_raw_timestamp:
        seg.cds_raw_timestamp = upd.cds_raw_timestamp

    if target_state == SegmentStatus.MODEM_SUBMITTING.value:
        seg.submitted_at = seg.submitted_at or now_utc
    elif target_state == SegmentStatus.NETWORK_ACCEPTED.value:
        seg.submitted_at = seg.submitted_at or now_utc
        seg.accepted_at = seg.accepted_at or now_utc
    elif target_state == SegmentStatus.DELIVERED.value:
        seg.submitted_at = seg.submitted_at or now_utc
        seg.accepted_at = seg.accepted_at or now_utc
        seg.delivery_confirmed = True
        seg.delivered_at = now_utc
    elif target_state == SegmentStatus.DELIVERY_UNCERTAIN.value:
        seg.submitted_at = seg.submitted_at or now_utc
        seg.delivery_confirmed = False
        seg.failed_at = now_utc
        seg.error_code = upd.error_code or "INTERRUPTED_AFTER_MODEM_SUBMIT"
        seg.error_message = upd.error_message
    elif target_state == SegmentStatus.FAILED.value:
        seg.failed_at = now_utc
        seg.delivery_confirmed = False
        seg.error_code = upd.error_code
        seg.error_message = upd.error_message

    return seg


async def report_sms_transmission_result(
    db: AsyncSession,
    device: Device,
    message_ref: str,
    data: DeviceSmsResultRequest,
) -> DeviceSmsResultResponse:
    """
    Update transmission lifecycle status (and optional per-segment updates) reported by SIM800L / ESP32:
      PENDING / PARTIAL_RETRY / QUEUED -> SENT_TO_MODEM -> NETWORK_ACCEPTED -> DELIVERED | FAILED

    Enforces:
    - DELIVERED requires explicit `delivery_confirmed=True` (and all segments delivered for multipart).
    - NETWORK_ACCEPTED requires all segments carrier-accepted (+CMGS) for multipart.
    - Aggregate counters and partial-transmission state are computed strictly from validated segment rows.
    """
    patient = await validate_device_patient_binding(db, device)
    msg = await _find_message_by_ref(db, message_ref)
    if msg is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Message {message_ref!r} not found.",
        )

    if msg.device_id != device.id or msg.patient_id != patient.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Message does not belong to this authenticated device/patient binding.",
        )

    if msg.direction != MessageDirection.OUTGOING.value:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Transmission status reports apply only to OUTGOING messages.",
        )

    target_status = data.status

    # Guardrail: Never claim an SMS was delivered without explicit delivery report confirmation
    if target_status == MessageStatus.DELIVERED.value and not data.delivery_confirmed:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Cannot mark message DELIVERED without an actual carrier delivery report "
                "(delivery_confirmed=true). Report NETWORK_ACCEPTED if SIM800L only returned +CMGS."
            ),
        )

    now_utc = datetime.now(timezone.utc)
    device.last_seen = now_utc

    # Enforce active lease token check (rejects missing, stale, or superseded tokens)
    await _enforce_active_lease_token(db, device, msg, data.lease_token)

    # Validate top-level multipart hints if supplied
    if data.total_segments is not None and msg.total_segments and data.total_segments != msg.total_segments:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"total_segments mismatch on {msg.message_uid}: expected {msg.total_segments}, got {data.total_segments}.",
        )
    if data.concat_ref is not None and msg.concat_ref is not None and data.concat_ref != msg.concat_ref:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"concat_ref mismatch on {msg.message_uid}: expected {msg.concat_ref}, got {data.concat_ref}.",
        )

    # Collect per-segment updates (or map legacy single-part payload cleanly to segment 1 if present)
    updates_to_apply: List[DeviceSegmentResultUpdate] = []
    if data.segments:
        updates_to_apply.extend(data.segments)
    elif data.segment_update is not None:
        updates_to_apply.append(data.segment_update)
    elif (msg.total_segments or 1) == 1 and len(msg.segments or []) == 1:
        mapped_state = (
            SegmentStatus.MODEM_SUBMITTING.value
            if target_status == MessageStatus.SENT_TO_MODEM.value
            else target_status
        )
        updates_to_apply.append(
            DeviceSegmentResultUpdate(
                segment_index=1,
                total_segments=1,
                encoding=msg.sms_encoding if msg.sms_encoding in ("GSM7", "UCS2") else "GSM7",  # type: ignore[arg-type]
                concat_ref=msg.concat_ref,
                state=mapped_state,  # type: ignore[arg-type]
                sms_reference=data.sms_reference,
                delivery_confirmed=data.delivery_confirmed,
                cds_status_code=data.cds_status_code,
                cds_raw_timestamp=data.cds_raw_timestamp,
                error_code=data.error_code,
                error_message=data.error_message,
            )
        )

    for seg_upd in updates_to_apply:
        _apply_segment_update_validated(db, msg, seg_upd, now_utc)

    metrics = _sync_parent_counters_from_segments(msg)
    total_segs = metrics["total_segments"]
    has_seg_rows = len(metrics["segments"]) > 0

    # Strict multipart aggregate completeness checks (never promote prematurely!)
    if has_seg_rows and total_segs > 1:
        if target_status == MessageStatus.NETWORK_ACCEPTED.value and metrics["segments_accepted"] < total_segs:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"Cannot mark multipart message NETWORK_ACCEPTED: only "
                    f"{metrics['segments_accepted']}/{total_segs} segment(s) accepted by carrier (+CMGS)."
                ),
            )
        if target_status == MessageStatus.DELIVERED.value and metrics["segments_delivered"] < total_segs:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"Cannot mark multipart message DELIVERED: only "
                    f"{metrics['segments_delivered']}/{total_segs} segment(s) confirmed via +CDS."
                ),
            )

    # Idempotent retry on identical status report (still commits validated segment updates)
    if msg.status == target_status:
        if data.sms_reference and not has_seg_rows and not msg.sms_reference:
            msg.sms_reference = data.sms_reference
        if data.retry_count is not None and data.retry_count > msg.retry_count:
            msg.retry_count = data.retry_count
        await db.commit()
        return DeviceSmsResultResponse(
            status="updated",
            message_uid=msg.message_uid,
            message_id=msg.id,
            delivery_status=msg.status,
            sms_reference=msg.sms_reference,
            sms_encoding=msg.sms_encoding,
            concat_ref=msg.concat_ref,
            total_segments=total_segs,
            segments_accepted=metrics["segments_accepted"],
            segments_delivered=metrics["segments_delivered"],
            has_partial_transmission=metrics["has_partial_transmission"],
            segments=[_to_segment_public(s) for s in metrics["segments"]],
            delivery_confirmed=msg.delivery_confirmed,
            updated_at=now_utc,
        )

    # Disallow state modifications once permanently DELIVERED
    if msg.status == MessageStatus.DELIVERED.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Message {msg.message_uid!r} is already DELIVERED and cannot transition to {target_status!r}.",
        )

    # Disallow implicit transitions out of FAILED without doctor retry
    if msg.status == MessageStatus.FAILED.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Message {msg.message_uid!r} is marked FAILED. Doctor retry is required before re-sending.",
        )

    # Disallow implicit transitions out of DELIVERY_UNCERTAIN without explicit doctor decision
    # EXCEPT allowing late +CMGS NETWORK_ACCEPTED / +CDS DELIVERED reconciliation if modem confirmed
    if msg.status == MessageStatus.DELIVERY_UNCERTAIN.value and target_status not in (
        MessageStatus.NETWORK_ACCEPTED.value,
        MessageStatus.DELIVERED.value,
        MessageStatus.FAILED.value,
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Message {msg.message_uid!r} is DELIVERY_UNCERTAIN due to interrupted transmission; "
                "cannot revert without explicit doctor retry or carrier confirmation."
            ),
        )

    # Enforce monotonic forward progression for non-FAILED / non-UNCERTAIN transitions
    if target_status == MessageStatus.DELIVERY_UNCERTAIN.value:
        current_rank = OUTGOING_STATUS_RANK.get(msg.status, -1)
        if current_rank >= OUTGOING_STATUS_RANK[MessageStatus.NETWORK_ACCEPTED.value]:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Message {msg.message_uid!r} already reached {msg.status!r} and cannot "
                    "downgrade to DELIVERY_UNCERTAIN."
                ),
            )
    elif target_status != MessageStatus.FAILED.value:
        current_rank = OUTGOING_STATUS_RANK.get(msg.status, -1)
        target_rank = OUTGOING_STATUS_RANK.get(target_status, -1)
        if target_rank < current_rank:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Invalid backward SMS status transition from {msg.status!r} to {target_status!r}.",
            )

    # Ensure retrieval ack flags are set if ack response had been lost earlier
    if not msg.device_acknowledged:
        msg.device_acknowledged = True
        msg.device_acknowledged_at = msg.device_acknowledged_at or now_utc
    if msg.retrieved_at is None:
        msg.retrieved_at = now_utc

    msg.status = target_status
    if data.sms_reference and not has_seg_rows:
        msg.sms_reference = data.sms_reference.strip()
    if data.retry_count is not None:
        msg.retry_count = max(msg.retry_count, data.retry_count)

    if target_status == MessageStatus.SENT_TO_MODEM.value:
        msg.sent_to_modem_at = msg.sent_to_modem_at or now_utc
    elif target_status == MessageStatus.NETWORK_ACCEPTED.value:
        msg.sent_to_modem_at = msg.sent_to_modem_at or now_utc
        msg.network_accepted_at = msg.network_accepted_at or now_utc
    elif target_status == MessageStatus.DELIVERED.value:
        msg.sent_to_modem_at = msg.sent_to_modem_at or now_utc
        msg.network_accepted_at = msg.network_accepted_at or now_utc
        msg.delivery_confirmed = True
        msg.delivered_at = now_utc
    elif target_status == MessageStatus.DELIVERY_UNCERTAIN.value:
        msg.sent_to_modem_at = msg.sent_to_modem_at or now_utc
        msg.delivery_confirmed = False
        msg.failed_at = now_utc
        msg.error_code = data.error_code or "INTERRUPTED_AFTER_MODEM_SUBMIT"
        msg.error_message = (
            data.error_message
            or "Power or cellular link lost after modem submission before carrier confirmation; not auto-resent to prevent duplicate SMS."
        )
    elif target_status == MessageStatus.FAILED.value:
        msg.failed_at = now_utc
        msg.error_code = data.error_code
        msg.error_message = data.error_message

    audit = AuditEvent(
        event_type=(
            "sms_transmission_uncertain"
            if target_status == MessageStatus.DELIVERY_UNCERTAIN.value
            else "sms_transmission_result"
        ),
        actor_type="device",
        actor_id=device.device_id,
        resource_type="patient_message",
        resource_id=msg.message_uid,
        detail=(
            f"SMS {msg.message_uid} updated to {target_status} "
            f"(accepted={metrics['segments_accepted']}/{total_segs}, "
            f"delivered={metrics['segments_delivered']}/{total_segs})"
            + (f" (ref={msg.sms_reference})" if msg.sms_reference else "")
            + (f" (error={msg.error_code})" if msg.error_code else "")
        ),
    )
    db.add(audit)
    await db.commit()

    logger.info(
        "SMS status updated uid=%s device=%s status=%s parts=%d/%d",
        msg.message_uid,
        device.device_id,
        target_status,
        metrics["segments_accepted"],
        total_segs,
    )

    return DeviceSmsResultResponse(
        status="updated",
        message_uid=msg.message_uid,
        message_id=msg.id,
        delivery_status=msg.status,
        sms_reference=msg.sms_reference,
        sms_encoding=msg.sms_encoding,
        concat_ref=msg.concat_ref,
        total_segments=total_segs,
        segments_accepted=metrics["segments_accepted"],
        segments_delivered=metrics["segments_delivered"],
        has_partial_transmission=metrics["has_partial_transmission"],
        segments=[_to_segment_public(s) for s in metrics["segments"]],
        delivery_confirmed=msg.delivery_confirmed,
        updated_at=now_utc,
    )


async def reconcile_cds_delivery_report(
    db: AsyncSession,
    device: Device,
    data: DeviceDeliveryReportRequest,
) -> DeviceDeliveryReportResponse:
    """
    Independently verify and correlate an incoming GSM +CDS delivery report.
    - ESP32 message_uid, segment_index, and concat_ref are treated strictly as hints.
    - Matches ONLY when authenticated device, normalized recipient_phone, SMSC MR,
      unconfirmed candidate state, and causal timestamps uniquely identify 1 segment.
    - Ambiguous matches (> 1 open candidate) are left unconfirmed and audited.
    """
    await validate_device_patient_binding(db, device)
    now_utc = datetime.now(timezone.utc)
    device.last_seen = now_utc

    clean_mr = data.sms_reference.strip()
    parsed_cds_dt = _as_utc(data.cds_timestamp) or _parse_gsm_scts(data.cds_raw_timestamp)

    # Reject non-causal future timestamps (> 5 min ahead of server clock)
    if parsed_cds_dt is not None and parsed_cds_dt > now_utc + timedelta(minutes=5):
        db.add(
            AuditEvent(
                event_type="sms_cds_rejected_timestamp",
                actor_type="device",
                actor_id=device.device_id,
                resource_type="device",
                resource_id=device.device_id,
                detail=f"Rejected +CDS MR={clean_mr}: future timestamp {parsed_cds_dt.isoformat()}.",
            )
        )
        await db.commit()
        return DeviceDeliveryReportResponse(
            matched=False,
            ambiguous=False,
            candidate_count=0,
            delivery_confirmed=False,
            detail="Delivery report timestamp exceeds valid causality window; left unconfirmed.",
        )

    stmt = (
        select(MessageSegment)
        .join(PatientMessage, MessageSegment.message_id == PatientMessage.id)
        .options(selectinload(MessageSegment.message).selectinload(PatientMessage.segments))
        .where(
            PatientMessage.device_id == device.id,
            PatientMessage.direction == MessageDirection.OUTGOING.value,
            MessageSegment.sms_reference == clean_mr,
            MessageSegment.state.in_(
                [
                    SegmentStatus.NETWORK_ACCEPTED.value,
                    SegmentStatus.DELIVERY_UNCERTAIN.value,
                ]
            ),
            MessageSegment.delivery_confirmed.is_(False),
        )
        .order_by(MessageSegment.accepted_at.asc().nullslast(), MessageSegment.id.asc())
    )
    raw_candidates = list((await db.execute(stmt)).scalars().all())

    verified_candidates: List[MessageSegment] = []
    effective_cds_dt = parsed_cds_dt or now_utc
    for cand in raw_candidates:
        parent = cand.message
        if not phones_match(parent.recipient_phone, data.recipient_phone):
            continue
        ref_dt = _as_utc(cand.accepted_at or cand.submitted_at or parent.network_accepted_at)
        if ref_dt is not None:
            if effective_cds_dt < (ref_dt - timedelta(seconds=120)) or effective_cds_dt > (
                ref_dt + timedelta(days=7)
            ):
                continue
        verified_candidates.append(cand)

    # Validate non-authoritative ESP32 hints: audit any mismatch/spoof attempt
    if data.matched_message_uid or data.matched_segment_index is not None or data.concat_ref is not None:
        hint_matches = [
            c
            for c in verified_candidates
            if (not data.matched_message_uid or c.message.message_uid == data.matched_message_uid)
            and (data.matched_segment_index is None or c.segment_index == data.matched_segment_index)
            and (data.concat_ref is None or c.concat_ref == data.concat_ref)
        ]
        if not hint_matches and verified_candidates:
            db.add(
                AuditEvent(
                    event_type="sms_cds_hint_rejected",
                    actor_type="device",
                    actor_id=device.device_id,
                    resource_type="device",
                    resource_id=device.device_id,
                    detail=(
                        f"Ignored inconsistent +CDS correlation hints (uid={data.matched_message_uid}, "
                        f"part={data.matched_segment_index}, cref={data.concat_ref}) for MR={clean_mr}."
                    ),
                )
            )

    if not verified_candidates:
        await db.commit()
        return DeviceDeliveryReportResponse(
            matched=False,
            ambiguous=False,
            candidate_count=0,
            delivery_confirmed=False,
            detail="No verified open segment matched (device, recipient, MR, timestamp window).",
        )

    if len(verified_candidates) > 1:
        uids = ", ".join(
            sorted({f"{c.message.message_uid}#{c.segment_index}" for c in verified_candidates})
        )
        db.add(
            AuditEvent(
                event_type="sms_cds_ambiguous_match",
                actor_type="device",
                actor_id=device.device_id,
                resource_type="device",
                resource_id=device.device_id,
                detail=(
                    f"Ambiguous +CDS MR={clean_mr} for recipient {_mask_phone(data.recipient_phone)} "
                    f"matched {len(verified_candidates)} candidate(s) ({uids}); left unconfirmed."
                ),
            )
        )
        await db.commit()
        return DeviceDeliveryReportResponse(
            matched=False,
            ambiguous=True,
            candidate_count=len(verified_candidates),
            delivery_confirmed=False,
            detail=(
                f"Ambiguous +CDS match across {len(verified_candidates)} candidate segments; "
                "all left unconfirmed."
            ),
        )

    seg = verified_candidates[0]
    msg = seg.message
    seg.cds_status_code = data.cds_status_code
    if data.cds_raw_timestamp:
        seg.cds_raw_timestamp = data.cds_raw_timestamp

    code = data.cds_status_code
    if code == 0:
        seg.state = SegmentStatus.DELIVERED.value
        seg.delivery_confirmed = True
        seg.delivered_at = now_utc
        msg.sent_to_modem_at = msg.sent_to_modem_at or now_utc
        msg.network_accepted_at = msg.network_accepted_at or now_utc
        metrics = _sync_parent_counters_from_segments(msg)
        if metrics["segments_delivered"] == metrics["total_segments"]:
            msg.status = MessageStatus.DELIVERED.value
            msg.delivery_confirmed = True
            msg.delivered_at = now_utc
        detail_msg = (
            f"Confirmed +CDS TP-ST=0x00 for {msg.message_uid} segment "
            f"{seg.segment_index}/{metrics['total_segments']}."
        )
    elif 0x20 <= code <= 0x3F:
        # Temporary SMSC retry state: preserve NETWORK_ACCEPTED & delivery_confirmed=False
        metrics = _sync_parent_counters_from_segments(msg)
        detail_msg = (
            f"Temporary +CDS pending status 0x{code:02X} on {msg.message_uid} segment "
            f"{seg.segment_index}; kept unconfirmed."
        )
    else:
        # Permanent carrier +CDS delivery failure (e.g. 0x40..0x7F or unrecognized non-zero)
        seg.state = SegmentStatus.FAILED.value
        seg.delivery_confirmed = False
        seg.failed_at = now_utc
        seg.error_code = f"CDS_0x{code:02X}"
        seg.error_message = f"Carrier +CDS reported permanent failure TP-ST=0x{code:02X} on segment {seg.segment_index}."
        metrics = _sync_parent_counters_from_segments(msg)
        msg.status = MessageStatus.FAILED.value
        msg.delivery_confirmed = False
        msg.failed_at = now_utc
        msg.error_code = seg.error_code
        msg.error_message = (
            f"Segment {seg.segment_index}/{metrics['total_segments']} rejected in +CDS "
            f"(TP-ST=0x{code:02X}); {metrics['segments_delivered']}/{metrics['total_segments']} delivered."
        )
        detail_msg = seg.error_message

    db.add(
        AuditEvent(
            event_type="sms_cds_reconciled",
            actor_type="device",
            actor_id=device.device_id,
            resource_type="patient_message",
            resource_id=msg.message_uid,
            detail=detail_msg,
        )
    )
    await db.commit()

    return DeviceDeliveryReportResponse(
        matched=True,
        ambiguous=False,
        candidate_count=1,
        message_uid=msg.message_uid,
        segment_index=seg.segment_index,
        segment_state=seg.state,
        delivery_status=msg.status,
        segments_accepted=metrics["segments_accepted"],
        segments_delivered=metrics["segments_delivered"],
        total_segments=metrics["total_segments"],
        delivery_confirmed=msg.delivery_confirmed,
        detail=detail_msg,
    )


# ===========================================================================
# CAPABILITY D: Device Uploads Incoming SMS Received from Patient
# ===========================================================================

_MULTIPART_REF_PATTERN = re.compile(
    r"^CREF-([A-Za-z0-9_]+)-(\d+)/(\d+)$", re.IGNORECASE
)
_MULTIPART_MERGE_WINDOW_SECONDS = 24 * 3600


@dataclass(frozen=True)
class _ParsedMultipartRef:
    ref_str: str
    ref_int: Optional[int]
    seq: int
    total: int

    @property
    def group_tag(self) -> str:
        return f"CREF-{self.ref_str}-{self.total}"[:128]


def _parse_incoming_multipart_ref(raw: Optional[str]) -> Optional[_ParsedMultipartRef]:
    """
    Parse UDH multipart_ref formatted like 'CREF-<ref>-<seq>/<total>'.
    Returns None when absent/untagged (single-part SMS). Raises HTTP 422 on
    malformed CREF-* bounds.
    """
    if not raw or not raw.strip():
        return None
    cleaned = raw.strip()
    match = _MULTIPART_REF_PATTERN.match(cleaned)
    if not match:
        if cleaned.upper().startswith("CREF-"):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid multipart_ref format {raw!r}; expected 'CREF-<ref>-<seq>/<total>'.",
            )
        return None

    ref_str = match.group(1)
    seq = int(match.group(2))
    total = int(match.group(3))
    if total < 1 or total > 255 or seq < 1 or seq > total:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid multipart_ref segment bounds in {raw!r} (seq={seq}, total={total}).",
        )

    ref_int: Optional[int] = None
    if ref_str.isdigit():
        parsed_num = int(ref_str)
        if 0 <= parsed_num <= 2_147_483_647:
            ref_int = parsed_num

    return _ParsedMultipartRef(
        ref_str=ref_str,
        ref_int=ref_int,
        seq=seq,
        total=total,
    )


def _infer_incoming_encoding(body: str) -> str:
    try:
        return plan_sms_segments(body).encoding
    except ValueError:
        return "UCS2" if any(ord(ch) > 127 for ch in body) else "GSM7"


def _reassemble_incoming_segments(
    segments: List[MessageSegment], total: int
) -> Tuple[str, int, bool]:
    """
    Reassemble incoming concatenated SMS segments strictly in 1..total order.
    Adjacent present segments join verbatim without injected spaces; missing gaps
    render a clear placeholder until all segments arrive.
    """
    by_idx = {
        s.segment_index: s.segment_body
        for s in segments
        if s.segment_body is not None
    }
    received_count = len(by_idx)
    is_complete = all(idx in by_idx for idx in range(1, total + 1))

    if is_complete:
        assembled = "".join(by_idx[idx] for idx in range(1, total + 1)).strip()
        return (assembled or "(empty)", received_count, True)

    pieces: List[str] = []
    for idx in range(1, total + 1):
        if idx in by_idx:
            pieces.append(by_idx[idx])
        else:
            placeholder = f"[…part {idx}/{total} pending…]"
            if pieces and not pieces[-1].endswith((" ", "\n", "\t")):
                pieces.append(" ")
            pieces.append(placeholder)
            if (
                idx < total
                and (idx + 1) in by_idx
                and not by_idx[idx + 1].startswith((" ", "\n", "\t"))
            ):
                pieces.append(" ")

    partial_text = "".join(pieces).strip()
    return (partial_text or "(empty)", received_count, False)


def _merge_sms_references(existing_ref: Optional[str], new_ref: Optional[str]) -> Optional[str]:
    refs: List[str] = []
    for raw in (existing_ref, new_ref):
        if not raw:
            continue
        for token in raw.split(","):
            cleaned = token.strip()
            if cleaned and cleaned not in refs:
                refs.append(cleaned)
    return ",".join(refs)[:128] if refs else None


async def _find_incoming_duplicate(
    db: AsyncSession, device_id: int, ext_id: str
) -> Optional[PatientMessage]:
    """Find existing incoming PatientMessage matching ext_id at parent or segment level."""
    msg_stmt = (
        select(PatientMessage)
        .options(selectinload(PatientMessage.segments))
        .where(
            PatientMessage.device_id == device_id,
            PatientMessage.direction == MessageDirection.INCOMING.value,
            PatientMessage.idempotency_key == ext_id,
        )
    )
    existing = (await db.execute(msg_stmt)).scalar_one_or_none()
    if existing is not None:
        return existing

    seg_stmt = (
        select(MessageSegment)
        .join(PatientMessage, MessageSegment.message_id == PatientMessage.id)
        .options(
            selectinload(MessageSegment.message).selectinload(PatientMessage.segments)
        )
        .where(
            PatientMessage.device_id == device_id,
            PatientMessage.direction == MessageDirection.INCOMING.value,
            MessageSegment.external_message_id == ext_id,
        )
    )
    seg_row = (await db.execute(seg_stmt)).scalar_one_or_none()
    return seg_row.message if seg_row is not None else None


async def _find_matching_multipart_parent(
    db: AsyncSession,
    *,
    device_id: int,
    patient_id: int,
    norm_sender: str,
    parsed_mp: _ParsedMultipartRef,
    msg_received_at: datetime,
) -> Optional[PatientMessage]:
    """
    Locate an open incoming multipart PatientMessage for the same sender/device,
    CREF-<ref>, and total segment count within the concatenation time window whose
    target segment_index is not yet populated.
    """
    stmt = (
        select(PatientMessage)
        .options(selectinload(PatientMessage.segments))
        .where(
            PatientMessage.device_id == device_id,
            PatientMessage.patient_id == patient_id,
            PatientMessage.direction == MessageDirection.INCOMING.value,
            PatientMessage.sender_phone == norm_sender,
            PatientMessage.total_segments == parsed_mp.total,
        )
    )
    if parsed_mp.ref_int is not None:
        stmt = stmt.where(PatientMessage.concat_ref == parsed_mp.ref_int)
    else:
        stmt = stmt.where(PatientMessage.external_message_id == parsed_mp.group_tag)

    stmt = stmt.order_by(PatientMessage.created_at.desc(), PatientMessage.id.desc()).limit(10)
    candidates = list((await db.execute(stmt)).scalars().all())
    for cand in candidates:
        cand_ts = _as_utc(cand.received_at or cand.created_at)
        if cand_ts is not None:
            if abs((cand_ts - msg_received_at).total_seconds()) > _MULTIPART_MERGE_WINDOW_SECONDS:
                continue
        existing_indices = {s.segment_index for s in (cand.segments or [])}
        if not existing_indices:
            # Legacy un-segmented row; do not mutate historical data.
            continue
        if parsed_mp.seq in existing_indices:
            # Slot already populated by a distinct message sharing this concat_ref.
            continue
        if len(existing_indices) >= parsed_mp.total:
            continue
        return cand
    return None


def _maybe_verify_patient_otp_from_sms(
    db: AsyncSession,
    *,
    patient: Patient,
    device: Device,
    body: str,
    raw_sender: str,
    phone_match: Optional[bool],
    now_utc: datetime,
) -> None:
    """Complete active phone-reachability OTP challenge if SMS contains valid code."""
    if not (
        phone_match is True
        and patient.phone_verification_code_hash
        and patient.phone_verification_expires_at
    ):
        return

    expires_at = _as_utc(patient.phone_verification_expires_at)
    otp_candidate = _extract_verification_otp(body)
    if otp_candidate and expires_at and now_utc <= expires_at:
        from app.services.patient_service import verify_phone_verification_code

        if verify_phone_verification_code(
            patient.patient_id, otp_candidate, patient.phone_verification_code_hash
        ):
            patient.phone_verified = True
            patient.phone_verified_at = now_utc
            patient.phone_verified_by = f"device:{device.device_id}"
            patient.phone_verification_method = "sms_challenge_reply"
            patient.phone_verification_code_hash = None
            patient.phone_verification_expires_at = None
            db.add(
                AuditEvent(
                    event_type="patient_phone_verified_via_sms",
                    actor_type="device",
                    actor_id=device.device_id,
                    resource_type="patient",
                    resource_id=patient.patient_id,
                    detail=(
                        f"Patient {patient.patient_id} phone reachability confirmed via "
                        f"SMS OTP reply from {_mask_phone(raw_sender)}. Caller ID remains advisory."
                    ),
                )
            )


def _build_duplicate_incoming_response(
    existing: PatientMessage,
    patient_code: str,
    device_code: str,
) -> DeviceIncomingSmsResponse:
    total = int(existing.total_segments or 1)
    segs = list(existing.segments or [])
    seg_bodies = [s for s in segs if s.segment_body is not None]
    if total > 1 and seg_bodies:
        rec_count = len(seg_bodies)
        complete = all(
            any(s.segment_index == idx and s.segment_body is not None for s in segs)
            for idx in range(1, total + 1)
        )
    else:
        rec_count = total
        complete = True
    return DeviceIncomingSmsResponse(
        status="duplicate",
        accepted=False,
        is_duplicate=True,
        id=existing.id,
        message_uid=existing.message_uid,
        patient_id=patient_code,
        device_id=device_code,
        received_at=existing.received_at or existing.created_at,
        total_segments=total,
        segments_received=rec_count,
        reassembly_complete=complete,
    )


async def ingest_incoming_sms(
    db: AsyncSession,
    device: Device,
    data: DeviceIncomingSmsRequest,
) -> DeviceIncomingSmsResponse:
    """
    Ingest an incoming SMS read from SIM800L by the ESP32.
    Enforces:
    - Authenticated device-to-patient relationship validation.
    - Reassembly of concatenated multi-part SMS sharing CREF-<ref> and <total>
      in exact 1..total order (including out-of-order segment arrivals).
    - Idempotency on (device_id, INCOMING, external_message_id) at both parent
      and segment levels to prevent duplicates across GPRS disconnection retries.
    """
    patient = await validate_device_patient_binding(
        db, device, supplied_patient_code=data.patient_id
    )
    now_utc = datetime.now(timezone.utc)
    raw_sender = data.sender_phone.strip()
    norm_sender = normalize_phone_e164(raw_sender, strict=False) or raw_sender
    norm_recipient = normalize_phone_e164(
        data.recipient_phone or device.sim_phone_number, strict=False
    )
    msg_received_at = _as_utc(data.received_at) or now_utc
    ext_id = (
        data.external_message_id.strip()
        if data.external_message_id
        else f"IN-{device.device_id}-{_compute_incoming_metadata_fingerprint(device.device_id, norm_sender, msg_received_at, data.body, raw_modem_timestamp=data.raw_modem_timestamp, service_center=data.service_center, multipart_ref=data.multipart_ref)[:24]}"
    )

    parsed_mp = _parse_incoming_multipart_ref(data.multipart_ref)

    # Deduplicate strictly by composite device external_message_id (parent or segment).
    existing = await _find_incoming_duplicate(db, device.id, ext_id)
    if existing is not None:
        device.last_seen = now_utc
        db.add(
            AuditEvent(
                event_type="sms_incoming_duplicate",
                actor_type="device",
                actor_id=device.device_id,
                resource_type="patient_message",
                resource_id=existing.message_uid,
                detail=(
                    f"Duplicate incoming SMS ignored for device {device.device_id} "
                    f"(external_id={ext_id})."
                ),
            )
        )
        await db.commit()
        logger.info(
            "Duplicate incoming SMS suppressed device=%s uid=%s",
            device.device_id,
            existing.message_uid,
        )
        return _build_duplicate_incoming_response(
            existing, patient.patient_id, device.device_id
        )

    phone_match = phones_match(norm_sender, patient.phone_number)
    sender_display = (
        f"{patient.full_name} (Verified Phone)"
        if (phone_match is True and patient.phone_verified)
        else patient.full_name
        if phone_match is True
        else f"Sender {_mask_phone(norm_sender)}"
        if phone_match is False
        else patient.full_name
    )

    # ------------------------------------------------------------------
    # Single-part incoming SMS (multipart_ref absent / un-tagged)
    # ------------------------------------------------------------------
    if parsed_mp is None:
        message_uid = f"msg_{uuid.uuid4().hex[:16]}"
        msg = PatientMessage(
            message_uid=message_uid,
            patient_id=patient.id,
            device_id=device.id,
            direction=MessageDirection.INCOMING.value,
            body=data.body,
            sender_name=sender_display,
            sender_phone=norm_sender,
            raw_sender_phone=raw_sender,
            recipient_name="Attending Physician",
            recipient_phone=norm_recipient,
            status=MessageStatus.RECEIVED.value,
            sms_reference=data.sms_reference,
            delivery_confirmed=True,
            device_acknowledged=True,
            device_acknowledged_at=now_utc,
            idempotency_key=ext_id,
            external_message_id=ext_id,
            sender_phone_matches_patient=phone_match,
            received_at=msg_received_at,
        )

        _maybe_verify_patient_otp_from_sms(
            db,
            patient=patient,
            device=device,
            body=data.body,
            raw_sender=raw_sender,
            phone_match=phone_match,
            now_utc=now_utc,
        )

        try:
            db.add(msg)
            device.last_seen = now_utc
            await db.flush()
            db.add(
                AuditEvent(
                    event_type="sms_incoming_received",
                    actor_type="device",
                    actor_id=device.device_id,
                    resource_type="patient_message",
                    resource_id=message_uid,
                    detail=(
                        f"Received incoming SMS {message_uid} for patient {patient.patient_id} "
                        f"from {_mask_phone(data.sender_phone)} via device {device.device_id}."
                    ),
                )
            )
            await db.commit()
        except IntegrityError:
            await db.rollback()
            dup_existing = await _find_incoming_duplicate(db, device.id, ext_id)
            if dup_existing is not None:
                return _build_duplicate_incoming_response(
                    dup_existing, patient.patient_id, device.device_id
                )
            raise

        logger.info(
            "Incoming SMS stored uid=%s patient=%s device=%s",
            message_uid,
            patient.patient_id,
            device.device_id,
        )
        return DeviceIncomingSmsResponse(
            status="received",
            accepted=True,
            is_duplicate=False,
            id=msg.id,
            message_uid=msg.message_uid,
            patient_id=patient.patient_id,
            device_id=device.device_id,
            received_at=msg_received_at,
            total_segments=1,
            segments_received=1,
            reassembly_complete=True,
        )

    # ------------------------------------------------------------------
    # Multi-part incoming SMS (CREF-<ref>-<seq>/<total>) reassembly
    # ------------------------------------------------------------------
    seg_encoding = _infer_incoming_encoding(data.body)
    parent = await _find_matching_multipart_parent(
        db,
        device_id=device.id,
        patient_id=patient.id,
        norm_sender=norm_sender,
        parsed_mp=parsed_mp,
        msg_received_at=msg_received_at,
    )

    is_new_parent = parent is None
    if parent is None:
        message_uid = f"msg_{uuid.uuid4().hex[:16]}"
        parent = PatientMessage(
            message_uid=message_uid,
            patient_id=patient.id,
            device_id=device.id,
            direction=MessageDirection.INCOMING.value,
            body=data.body.strip() or "(empty)",
            sender_name=sender_display,
            sender_phone=norm_sender,
            raw_sender_phone=raw_sender,
            recipient_name="Attending Physician",
            recipient_phone=norm_recipient,
            status=MessageStatus.RECEIVED.value,
            sms_reference=data.sms_reference,
            sms_encoding=seg_encoding,
            concat_ref=parsed_mp.ref_int,
            total_segments=parsed_mp.total,
            segments_accepted=0,
            segments_delivered=0,
            delivery_confirmed=True,
            device_acknowledged=True,
            device_acknowledged_at=now_utc,
            idempotency_key=f"MP-{message_uid}",
            external_message_id=parsed_mp.group_tag,
            sender_phone_matches_patient=phone_match,
            received_at=msg_received_at,
            segments=[],
        )
        db.add(parent)
        await db.flush()
        current_segments: List[MessageSegment] = []
    else:
        current_segments = list(parent.segments or [])
        if seg_encoding == "UCS2" and parent.sms_encoding != "UCS2":
            parent.sms_encoding = "UCS2"
        parent.sms_reference = _merge_sms_references(parent.sms_reference, data.sms_reference)
        existing_rec = _as_utc(parent.received_at)
        if existing_rec is None or msg_received_at < existing_rec:
            parent.received_at = msg_received_at
        if parent.status == MessageStatus.READ_BY_DOCTOR.value:
            # Ensure newly arriving late parts re-surface the message as unread for doctor review.
            parent.status = MessageStatus.RECEIVED.value
            parent.reviewed_at = None
            parent.reviewed_by_doctor_id = None

    new_seg = MessageSegment(
        message_id=parent.id,
        segment_index=parsed_mp.seq,
        total_segments=parsed_mp.total,
        encoding=seg_encoding,
        concat_ref=parsed_mp.ref_int,
        state=SegmentStatus.DELIVERED.value,
        sms_reference=(data.sms_reference.strip()[:32] if data.sms_reference else None),
        delivery_confirmed=True,
        cds_raw_timestamp=(
            data.raw_modem_timestamp.strip()[:48] if data.raw_modem_timestamp else None
        ),
        external_message_id=ext_id,
        segment_body=data.body,
        delivered_at=msg_received_at,
    )
    db.add(new_seg)
    current_segments.append(new_seg)

    assembled_body, rec_count, is_complete = _reassemble_incoming_segments(
        current_segments, parsed_mp.total
    )
    parent.body = assembled_body
    parent.segments_accepted = rec_count
    parent.segments_delivered = rec_count

    if is_complete:
        _maybe_verify_patient_otp_from_sms(
            db,
            patient=patient,
            device=device,
            body=assembled_body,
            raw_sender=raw_sender,
            phone_match=phone_match,
            now_utc=now_utc,
        )

    try:
        device.last_seen = now_utc
        await db.flush()
        db.add(
            AuditEvent(
                event_type="sms_incoming_received",
                actor_type="device",
                actor_id=device.device_id,
                resource_type="patient_message",
                resource_id=parent.message_uid,
                detail=(
                    f"{'Created' if is_new_parent else 'Merged'} incoming multipart SMS "
                    f"{parent.message_uid} part {parsed_mp.seq}/{parsed_mp.total} "
                    f"({rec_count}/{parsed_mp.total} received) for patient {patient.patient_id} "
                    f"from {_mask_phone(data.sender_phone)} via device {device.device_id}."
                ),
            )
        )
        await db.commit()
    except IntegrityError:
        await db.rollback()
        dup_existing = await _find_incoming_duplicate(db, device.id, ext_id)
        if dup_existing is not None:
            return _build_duplicate_incoming_response(
                dup_existing, patient.patient_id, device.device_id
            )
        raise

    logger.info(
        "Incoming multipart SMS %s part %d/%d merged uid=%s patient=%s complete=%s",
        parsed_mp.group_tag,
        parsed_mp.seq,
        parsed_mp.total,
        parent.message_uid,
        patient.patient_id,
        is_complete,
    )

    return DeviceIncomingSmsResponse(
        status="received",
        accepted=True,
        is_duplicate=False,
        id=parent.id,
        message_uid=parent.message_uid,
        patient_id=patient.patient_id,
        device_id=device.device_id,
        received_at=_as_utc(parent.received_at) or msg_received_at,
        total_segments=parsed_mp.total,
        segments_received=rec_count,
        reassembly_complete=is_complete,
    )


# ===========================================================================
# CAPABILITY E: Doctor Retrieves Patient Message History
# ===========================================================================

async def get_patient_message_history(
    db: AsyncSession,
    patient: Patient,
    direction: Optional[str] = None,
    status_filter: Optional[str] = None,
    order: str = "asc",
    skip: int = 0,
    limit: int = 100,
) -> Tuple[List[PatientMessagePublic], int, int]:
    """
    Retrieve paginated conversation history for a patient along with total and unread counts.
    """
    query = (
        select(PatientMessage)
        .where(PatientMessage.patient_id == patient.id)
        .options(
            selectinload(PatientMessage.patient),
            selectinload(PatientMessage.device),
            selectinload(PatientMessage.doctor),
            selectinload(PatientMessage.reviewed_by_doctor),
            selectinload(PatientMessage.segments),
        )
    )

    if direction:
        query = query.where(PatientMessage.direction == direction.upper())
    if status_filter:
        query = query.where(PatientMessage.status == status_filter.upper())

    count_q = select(func.count()).select_from(query.subquery())
    total = (await db.execute(count_q)).scalar_one()

    unread_q = select(func.count()).select_from(PatientMessage).where(
        PatientMessage.patient_id == patient.id,
        PatientMessage.direction == MessageDirection.INCOMING.value,
        PatientMessage.status == MessageStatus.RECEIVED.value,
    )
    unread_count = (await db.execute(unread_q)).scalar_one()

    order_expr = (
        PatientMessage.created_at.desc()
        if order.lower() == "desc"
        else PatientMessage.created_at.asc()
    )
    res = await db.execute(
        query.order_by(order_expr, PatientMessage.id.asc() if order.lower() != "desc" else PatientMessage.id.desc())
        .offset(skip)
        .limit(limit)
    )
    rows = res.scalars().all()
    return [_to_public_message(r) for r in rows], total, unread_count


# ===========================================================================
# CAPABILITY G: Doctor Marks Incoming Messages Reviewed & Retry Failed
# ===========================================================================

async def mark_incoming_message_reviewed(
    db: AsyncSession,
    message_ref: str,
    doctor: DoctorUser,
) -> PatientMessagePublic:
    """Transition an INCOMING message from RECEIVED -> READ_BY_DOCTOR."""
    msg = await _find_message_by_ref(db, message_ref)
    if msg is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Message {message_ref!r} not found.",
        )

    if msg.direction != MessageDirection.INCOMING.value:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Only INCOMING patient messages can be marked as READ_BY_DOCTOR.",
        )

    if msg.status == MessageStatus.READ_BY_DOCTOR.value:
        return _to_public_message(msg)

    now_utc = datetime.now(timezone.utc)
    msg.status = MessageStatus.READ_BY_DOCTOR.value
    msg.reviewed_at = now_utc
    msg.reviewed_by_doctor_id = doctor.id

    audit = AuditEvent(
        event_type="sms_incoming_reviewed",
        actor_type="doctor",
        actor_id=doctor.username,
        resource_type="patient_message",
        resource_id=msg.message_uid,
        detail=f"Doctor {doctor.username} marked incoming SMS {msg.message_uid} as reviewed.",
    )
    db.add(audit)
    await db.commit()

    refreshed = await _find_message_by_ref(db, msg.message_uid)
    assert refreshed is not None
    return _to_public_message(refreshed)


async def mark_patient_messages_reviewed(
    db: AsyncSession,
    patient: Patient,
    doctor: DoctorUser,
) -> int:
    """Mark all unread INCOMING messages for a patient as READ_BY_DOCTOR."""
    res = await db.execute(
        select(PatientMessage).where(
            PatientMessage.patient_id == patient.id,
            PatientMessage.direction == MessageDirection.INCOMING.value,
            PatientMessage.status == MessageStatus.RECEIVED.value,
        )
    )
    unread_rows = list(res.scalars().all())
    if not unread_rows:
        return 0

    now_utc = datetime.now(timezone.utc)
    for m in unread_rows:
        m.status = MessageStatus.READ_BY_DOCTOR.value
        m.reviewed_at = now_utc
        m.reviewed_by_doctor_id = doctor.id

    audit = AuditEvent(
        event_type="sms_patient_inbox_reviewed",
        actor_type="doctor",
        actor_id=doctor.username,
        resource_type="patient",
        resource_id=patient.patient_id,
        detail=f"Marked {len(unread_rows)} incoming SMS message(s) as reviewed for patient {patient.patient_id}.",
    )
    db.add(audit)
    await db.commit()
    return len(unread_rows)


async def retry_failed_outgoing_message(
    db: AsyncSession,
    message_ref: str,
    doctor: DoctorUser,
    options: Optional[RetryOutgoingMessageRequest] = None,
) -> PatientMessagePublic:
    """
    Re-queue eligible failed or unsent segments of an outgoing SMS without ever
    retransmitting carrier-accepted or confirmed delivered segments.
    DELIVERY_UNCERTAIN segments require explicit confirm_uncertain_resend=True.
    Sets parent status to PARTIAL_RETRY when previously accepted parts exist, or
    PENDING when 0 parts were carrier-accepted.
    """
    msg = await _find_message_by_ref(db, message_ref)
    if msg is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Message {message_ref!r} not found.",
        )
    if msg.direction != MessageDirection.OUTGOING.value:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Only OUTGOING messages can be retried.",
        )
    now_utc = datetime.now(timezone.utc)
    lease_exp = _as_utc(msg.lease_expires_at)
    is_expired_queued = msg.status == MessageStatus.QUEUED.value and (
        lease_exp is None or lease_exp <= now_utc
    )
    if msg.status not in (
        MessageStatus.FAILED.value,
        MessageStatus.DELIVERY_UNCERTAIN.value,
    ) and not is_expired_queued:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Only FAILED, DELIVERY_UNCERTAIN, or lease-expired QUEUED messages can be retried (current status: {msg.status}).",
        )

    dev_res = await db.execute(
        select(Device)
        .where(Device.patient_id == msg.patient_id, Device.is_active.is_(True))
        .order_by(Device.last_seen.desc().nullslast(), Device.id.desc())
    )
    active_dev = dev_res.scalars().first()
    if active_dev is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="No active hardware device assigned to patient for retry.",
        )

    confirm_uncertain = options.confirm_uncertain_resend if options else None
    retry_failed = options.retry_failed_segments if options else True
    retry_unsent = options.retry_unsent_segments if options else True

    segs = sorted(list(msg.segments or []), key=lambda s: s.segment_index)
    is_multipart = (msg.total_segments or 1) > 1 or len(segs) > 1

    # Single-part uncertain guard: if caller explicitly passed confirm_uncertain_resend=False, reject;
    # for multipart messages, ANY DELIVERY_UNCERTAIN segment requires confirm_uncertain_resend is True.
    uncertain_segs = [s for s in segs if s.state == SegmentStatus.DELIVERY_UNCERTAIN.value]
    if is_multipart and uncertain_segs and confirm_uncertain is not True:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Multipart message contains DELIVERY_UNCERTAIN segment(s) "
                f"{[s.segment_index for s in uncertain_segs]}. Explicit doctor confirmation "
                "(confirm_uncertain_resend=true) is required before retransmitting uncertain segments."
            ),
        )
    if not is_multipart and (
        msg.status == MessageStatus.DELIVERY_UNCERTAIN.value or uncertain_segs
    ) and confirm_uncertain is False:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="DELIVERY_UNCERTAIN message requires explicit doctor confirmation (confirm_uncertain_resend=true).",
        )

    reset_indices: List[int] = []
    if segs:
        for s in segs:
            if s.state in (SegmentStatus.NETWORK_ACCEPTED.value, SegmentStatus.DELIVERED.value):
                # Locked: NEVER reset or retransmit carrier-accepted or delivered segments!
                continue
            eligible = (
                (s.state == SegmentStatus.FAILED.value and retry_failed)
                or (s.state == SegmentStatus.UNSENT.value and retry_unsent)
                or (
                    s.state == SegmentStatus.DELIVERY_UNCERTAIN.value
                    and (confirm_uncertain is True or (not is_multipart and confirm_uncertain is None))
                )
            )
            if eligible:
                s.state = SegmentStatus.UNSENT.value
                s.sms_reference = None
                s.submitted_at = None
                s.accepted_at = None
                s.cds_status_code = None
                s.cds_raw_timestamp = None
                s.failed_at = None
                s.error_code = None
                s.error_message = None
                s.retry_count += 1
                reset_indices.append(s.segment_index)

        if not reset_indices:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="No eligible FAILED, UNSENT, or confirmed DELIVERY_UNCERTAIN segments remain to retry.",
            )

    metrics = _sync_parent_counters_from_segments(msg)
    has_accepted_parts = metrics["segments_accepted"] > 0

    msg.device_id = active_dev.id
    msg.status = (
        MessageStatus.PARTIAL_RETRY.value
        if (is_multipart and has_accepted_parts)
        else MessageStatus.PENDING.value
    )
    msg.device_acknowledged = False
    msg.device_acknowledged_at = None
    msg.lease_expires_at = None
    msg.lease_token = None
    msg.retrieved_at = None
    msg.failed_at = None
    msg.error_code = None
    msg.error_message = None
    msg.retry_count += 1

    audit = AuditEvent(
        event_type="sms_outgoing_retried",
        actor_type="doctor",
        actor_id=doctor.username,
        resource_type="patient_message",
        resource_id=msg.message_uid,
        detail=(
            f"Doctor {doctor.username} re-queued SMS {msg.message_uid} as {msg.status} "
            f"(retry #{msg.retry_count}, target_segments={reset_indices or [1]}, "
            f"locked_accepted={metrics['segments_accepted']}/{metrics['total_segments']})."
        ),
    )
    db.add(audit)
    await db.commit()

    refreshed = await _find_message_by_ref(db, msg.message_uid)
    assert refreshed is not None
    return _to_public_message(refreshed)


# ===========================================================================
# Doctor Dashboard Conversation Summary & Global Unread Count
# ===========================================================================

async def get_global_unread_count(db: AsyncSession) -> int:
    res = await db.execute(
        select(func.count())
        .select_from(PatientMessage)
        .where(
            PatientMessage.direction == MessageDirection.INCOMING.value,
            PatientMessage.status == MessageStatus.RECEIVED.value,
        )
    )
    return int(res.scalar_one())


async def get_conversations_summary(
    db: AsyncSession,
    search: Optional[str] = None,
) -> List[PatientConversationSummary]:
    """
    Build patient communication directory combining patient identity, registered phone,
    assigned SIM800L device, unread incoming counts, and latest message preview.
    """
    p_query = (
        select(Patient)
        .options(selectinload(Patient.devices))
        .where(Patient.is_archived.is_(False))
    )
    if search:
        pattern = f"%{search.strip()}%"
        p_query = p_query.where(
            Patient.full_name.ilike(pattern)
            | Patient.patient_id.ilike(pattern)
            | Patient.phone_number.ilike(pattern)
        )
    p_res = await db.execute(p_query.order_by(Patient.created_at.desc()))
    patients = list(p_res.scalars().all())
    if not patients:
        return []

    patient_ids = [p.id for p in patients]

    # Fetch aggregated message stats per patient
    agg_stmt = (
        select(
            PatientMessage.patient_id,
            func.count(PatientMessage.id).label("total_messages"),
            func.sum(
                case(
                    (
                        (PatientMessage.direction == MessageDirection.INCOMING.value)
                        & (PatientMessage.status == MessageStatus.RECEIVED.value),
                        1,
                    ),
                    else_=0,
                )
            ).label("unread_count"),
            func.sum(
                case(
                    (
                        (PatientMessage.direction == MessageDirection.OUTGOING.value)
                        & (
                            PatientMessage.status.in_(
                                [
                                    MessageStatus.PENDING.value,
                                    MessageStatus.PARTIAL_RETRY.value,
                                    MessageStatus.QUEUED.value,
                                    MessageStatus.SENT_TO_MODEM.value,
                                ]
                            )
                        ),
                        1,
                    ),
                    else_=0,
                )
            ).label("pending_outgoing_count"),
            func.sum(
                case(
                    (
                        (PatientMessage.direction == MessageDirection.OUTGOING.value)
                        & (PatientMessage.status == MessageStatus.DELIVERY_UNCERTAIN.value),
                        1,
                    ),
                    else_=0,
                )
            ).label("uncertain_outgoing_count"),
            func.sum(
                case(
                    (
                        (PatientMessage.direction == MessageDirection.OUTGOING.value)
                        & (PatientMessage.status == MessageStatus.FAILED.value),
                        1,
                    ),
                    else_=0,
                )
            ).label("failed_outgoing_count"),
        )
        .where(PatientMessage.patient_id.in_(patient_ids))
        .group_by(PatientMessage.patient_id)
    )
    agg_res = await db.execute(agg_stmt)
    stats_map = {row.patient_id: row for row in agg_res.all()}

    # Fetch latest message per patient
    latest_subq = (
        select(
            PatientMessage.patient_id,
            func.max(PatientMessage.id).label("max_id"),
        )
        .where(PatientMessage.patient_id.in_(patient_ids))
        .group_by(PatientMessage.patient_id)
        .subquery()
    )
    latest_res = await db.execute(
        select(PatientMessage).join(
            latest_subq, PatientMessage.id == latest_subq.c.max_id
        )
    )
    latest_map = {m.patient_id: m for m in latest_res.scalars().all()}

    summaries: List[PatientConversationSummary] = []
    for p in patients:
        assigned_dev = None
        if p.devices:
            active_devs = [d for d in p.devices if d.is_active]
            assigned_dev = active_devs[0] if active_devs else p.devices[0]

        st = stats_map.get(p.id)
        last_msg = latest_map.get(p.id)

        summaries.append(
            PatientConversationSummary(
                patient_db_id=p.id,
                patient_id=p.patient_id,
                full_name=p.full_name,
                phone_number=p.phone_number,
                phone_verified=bool(p.phone_verified),
                phone_verification_method=p.phone_verification_method,
                phone_verified_at=p.phone_verified_at,
                device_db_id=assigned_dev.id if assigned_dev else None,
                device_id=assigned_dev.device_id if assigned_dev else None,
                sim_phone_number=assigned_dev.sim_phone_number if assigned_dev else None,
                device_is_active=bool(assigned_dev.is_active) if assigned_dev else False,
                device_last_seen=assigned_dev.last_seen if assigned_dev else None,
                unread_count=int(st.unread_count or 0) if st else 0,
                total_messages=int(st.total_messages or 0) if st else 0,
                pending_outgoing_count=int(st.pending_outgoing_count or 0) if st else 0,
                uncertain_outgoing_count=int(st.uncertain_outgoing_count or 0) if st else 0,
                failed_outgoing_count=int(st.failed_outgoing_count or 0) if st else 0,
                last_message_uid=last_msg.message_uid if last_msg else None,
                last_message_direction=last_msg.direction if last_msg else None,
                last_message_body=last_msg.body if last_msg else None,
                last_message_status=last_msg.status if last_msg else None,
                last_message_at=last_msg.created_at if last_msg else None,
            )
        )

    # Sort: unread conversations first, then most recently active conversations, then remaining patients
    summaries.sort(
        key=lambda s: (
            s.unread_count > 0,
            s.last_message_at.timestamp() if s.last_message_at else 0.0,
        ),
        reverse=True,
    )
    return summaries
