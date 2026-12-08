"""
app/api/v1/endpoints/messages.py
Endpoints for bidirectional SMS patient communication:
- Authenticated ESP32 + SIM800L GPRS device polling, retrieval ACK, result reporting, and incoming SMS upload.
- Authenticated doctor portal conversation summaries, history, SMS sending, and review marking.
"""
from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Body, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    AuthPrincipal,
    assert_patient_scope,
    get_authenticated_device,
    get_current_active_doctor,
    get_current_principal,
    get_db,
)
from app.models.device import Device
from app.models.doctor import DoctorUser
from app.schemas.message import (
    DeviceDeliveryReportRequest,
    DeviceDeliveryReportResponse,
    DeviceIncomingSmsRequest,
    DeviceIncomingSmsResponse,
    DevicePendingMessagesResponse,
    DeviceResumeMessagesRequest,
    DeviceResumeMessagesResponse,
    DeviceRetrievalAckRequest,
    DeviceRetrievalAckResponse,
    DeviceSmsResultRequest,
    DeviceSmsResultResponse,
    OutgoingMessageCreate,
    PaginatedMessages,
    PatientConversationSummary,
    PatientMessagePublic,
    RetryOutgoingMessageRequest,
    UnreadCountResponse,
)
from app.services.message_service import (
    acknowledge_message_retrieval,
    create_outgoing_message,
    get_conversations_summary,
    get_global_unread_count,
    get_patient_message_history,
    get_pending_outgoing_for_device,
    ingest_incoming_sms,
    mark_incoming_message_reviewed,
    mark_patient_messages_reviewed,
    reconcile_cds_delivery_report,
    report_sms_transmission_result,
    resolve_patient_by_identifier,
    resume_queued_messages_for_device,
    retry_failed_outgoing_message,
)

router = APIRouter(tags=["Patient Communication"])


# ===========================================================================
# ESP32 + SIM800L GPRS Device Messaging Endpoints (X-Device-API-Key Required)
# ===========================================================================

@router.get(
    "/devices/{device_id}/messages/pending",
    response_model=DevicePendingMessagesResponse,
    summary="Device retrieves pending outgoing SMS messages",
)
async def device_get_pending_messages(
    limit: int = Query(10, ge=1, le=50, description="Max pending messages per poll batch"),
    device: Device = Depends(get_authenticated_device),
    db: AsyncSession = Depends(get_db),
) -> DevicePendingMessagesResponse:
    """
    Authenticated GPRS polling endpoint called periodically by ESP32.
    Returns outgoing SMS messages in PENDING state targeted to this device's assigned patient.
    """
    return await get_pending_outgoing_for_device(db, device, limit=limit)


@router.post(
    "/devices/{device_id}/messages/{message_ref}/acknowledge",
    response_model=DeviceRetrievalAckResponse,
    summary="Device acknowledges retrieval of an outgoing SMS (after NVS verify)",
)
async def device_acknowledge_retrieval(
    message_ref: str,
    payload: Optional[DeviceRetrievalAckRequest] = Body(default=None),
    device: Device = Depends(get_authenticated_device),
    db: AsyncSession = Depends(get_db),
) -> DeviceRetrievalAckResponse:
    """
    Idempotent confirmation by ESP32 that it persisted the full outgoing SMS into local
    non-volatile flash (NVS) and verified readback before calling AT+CMGS.
    Transitions PENDING -> QUEUED with a bounded device lease.
    """
    return await acknowledge_message_retrieval(db, device, message_ref, ack_options=payload)


@router.post(
    "/devices/{device_id}/messages/resume",
    response_model=DeviceResumeMessagesResponse,
    summary="Device resumes QUEUED outgoing messages after restart or lost connection",
)
async def device_resume_queued_messages(
    payload: Optional[DeviceResumeMessagesRequest] = Body(default=None),
    device: Device = Depends(get_authenticated_device),
    db: AsyncSession = Depends(get_db),
) -> DeviceResumeMessagesResponse:
    """
    Reclaim QUEUED outgoing messages for this device matching local NVS UIDs or expired leases,
    renewing the lease safely without auto-resending SENT_TO_MODEM / NETWORK_ACCEPTED messages.
    """
    req = payload or DeviceResumeMessagesRequest()
    return await resume_queued_messages_for_device(db, device, req)


@router.post(
    "/devices/{device_id}/messages/{message_ref}/status",
    response_model=DeviceSmsResultResponse,
    summary="Device reports SIM800L SMS transmission result",
)
async def device_report_sms_result(
    message_ref: str,
    payload: DeviceSmsResultRequest,
    device: Device = Depends(get_authenticated_device),
    db: AsyncSession = Depends(get_db),
) -> DeviceSmsResultResponse:
    """
    Report modem transmission lifecycle events:
    - SENT_TO_MODEM
    - NETWORK_ACCEPTED (+CMGS message reference)
    - DELIVERED (ONLY when confirmed by carrier +CDS delivery report with delivery_confirmed=true)
    - FAILED (with modem error_code and error_message)
    """
    return await report_sms_transmission_result(db, device, message_ref, payload)


@router.post(
    "/devices/{device_id}/messages/delivery-report",
    response_model=DeviceDeliveryReportResponse,
    summary="Device reports GSM +CDS delivery status report for multi-criteria segment matching",
)
async def device_report_cds_delivery(
    payload: DeviceDeliveryReportRequest,
    device: Device = Depends(get_authenticated_device),
    db: AsyncSession = Depends(get_db),
) -> DeviceDeliveryReportResponse:
    """
    Independently correlate a carrier +CDS status report using device, recipient_phone,
    SMSC MR, candidate segment state, and timestamps. Leaves ambiguous matches unconfirmed.
    """
    return await reconcile_cds_delivery_report(db, device, payload)


@router.post(
    "/devices/{device_id}/messages/incoming",
    response_model=DeviceIncomingSmsResponse,
    summary="Device uploads an incoming SMS received from patient",
)
async def device_upload_incoming_sms(
    payload: DeviceIncomingSmsRequest,
    device: Device = Depends(get_authenticated_device),
    db: AsyncSession = Depends(get_db),
) -> DeviceIncomingSmsResponse:
    """
    Authenticated idempotent upload of an incoming SMS read by ESP32 from SIM800L.
    Validates patient-to-device relationship and deduplicates retries via external_message_id.
    """
    return await ingest_incoming_sms(db, device, payload)


# ===========================================================================
# Doctor Portal Endpoints (JWT Bearer Token Required)
# ===========================================================================

@router.get(
    "/messages/conversations",
    response_model=List[PatientConversationSummary],
    summary="List patient communication conversations and unread summary",
)
async def list_conversations(
    search: Optional[str] = Query(None, description="Filter by patient name, ID, or phone"),
    db: AsyncSession = Depends(get_db),
    _: DoctorUser = Depends(get_current_active_doctor),
) -> List[PatientConversationSummary]:
    """Retrieve patient communication summary list for the PATIENT COMMUNICATION hub."""
    return await get_conversations_summary(db, search=search)


@router.get(
    "/messages/unread-count",
    response_model=UnreadCountResponse,
    summary="Get global count of unread incoming patient SMS messages",
)
async def get_unread_messages_count(
    db: AsyncSession = Depends(get_db),
    _: DoctorUser = Depends(get_current_active_doctor),
) -> UnreadCountResponse:
    """Return total incoming SMS messages awaiting doctor review (status = RECEIVED)."""
    count = await get_global_unread_count(db)
    return UnreadCountResponse(unread_count=count)


@router.get(
    "/patients/{patient_id}/messages",
    response_model=PaginatedMessages,
    summary="Retrieve bidirectional SMS message history for a patient",
)
async def get_patient_messages(
    patient_id: str,
    direction: Optional[str] = Query(None, description="Filter by direction: INCOMING or OUTGOING"),
    status_filter: Optional[str] = Query(None, alias="status", description="Filter by status"),
    order: str = Query("asc", description="Sort order by created_at: asc or desc"),
    page: int = Query(1, ge=1),
    size: int = Query(100, ge=1, le=250),
    db: AsyncSession = Depends(get_db),
    principal: AuthPrincipal = Depends(get_current_principal),
) -> PaginatedMessages:
    """Retrieve a patient's SMS conversation history and unread counter."""
    assert_patient_scope(principal, patient_id)
    patient = await resolve_patient_by_identifier(db, patient_id)
    skip = (page - 1) * size
    items, total, unread_count = await get_patient_message_history(
        db,
        patient=patient,
        direction=direction,
        status_filter=status_filter,
        order=order,
        skip=skip,
        limit=size,
    )
    return PaginatedMessages(
        items=items,
        total=total,
        unread_count=unread_count,
        page=page,
        size=size,
    )


@router.post(
    "/patients/{patient_id}/messages",
    response_model=PatientMessagePublic,
    status_code=status.HTTP_201_CREATED,
    summary="Doctor queues an outgoing SMS message for a patient",
)
async def send_patient_message(
    patient_id: str,
    payload: OutgoingMessageCreate,
    response: Response,
    db: AsyncSession = Depends(get_db),
    doctor: DoctorUser = Depends(get_current_active_doctor),
) -> PatientMessagePublic:
    """
    Create and queue an outgoing SMS message to be picked up by the patient's assigned
    ESP32 + SIM800L hardware node over GPRS. Supports idempotency_key deduplication.
    """
    patient = await resolve_patient_by_identifier(db, patient_id)
    msg_public, is_replay = await create_outgoing_message(db, patient, doctor, payload)
    if is_replay:
        response.status_code = status.HTTP_200_OK
    return msg_public


@router.post(
    "/patients/{patient_id}/messages/mark-reviewed",
    summary="Mark all unread incoming messages for a patient as reviewed",
)
async def review_all_patient_incoming_messages(
    patient_id: str,
    db: AsyncSession = Depends(get_db),
    doctor: DoctorUser = Depends(get_current_active_doctor),
) -> dict:
    """Transition all RECEIVED incoming SMS messages for this patient to READ_BY_DOCTOR."""
    patient = await resolve_patient_by_identifier(db, patient_id)
    updated_count = await mark_patient_messages_reviewed(db, patient, doctor)
    return {
        "patient_id": patient.patient_id,
        "reviewed_count": updated_count,
        "status": "READ_BY_DOCTOR",
    }


@router.post(
    "/messages/{message_ref}/review",
    response_model=PatientMessagePublic,
    summary="Mark a single incoming SMS message as reviewed by the doctor",
)
@router.patch(
    "/messages/{message_ref}/review",
    response_model=PatientMessagePublic,
    summary="Mark a single incoming SMS message as reviewed by the doctor",
)
async def review_single_incoming_message(
    message_ref: str,
    db: AsyncSession = Depends(get_db),
    doctor: DoctorUser = Depends(get_current_active_doctor),
) -> PatientMessagePublic:
    """Mark an incoming patient SMS message (status = RECEIVED) as READ_BY_DOCTOR."""
    return await mark_incoming_message_reviewed(db, message_ref, doctor)


@router.post(
    "/messages/{message_ref}/retry",
    response_model=PatientMessagePublic,
    summary="Re-queue eligible failed/unsent segments (never resends carrier-accepted parts)",
)
async def retry_outgoing_sms(
    message_ref: str,
    payload: Optional[RetryOutgoingMessageRequest] = Body(default=None),
    db: AsyncSession = Depends(get_db),
    doctor: DoctorUser = Depends(get_current_active_doctor),
) -> PatientMessagePublic:
    """
    Re-queue eligible failed or unsent SMS segments for pickup. Accepted/delivered segments
    remain locked and DELIVERY_UNCERTAIN segments require explicit confirm_uncertain_resend=true.
    """
    return await retry_failed_outgoing_message(db, message_ref, doctor, options=payload)
