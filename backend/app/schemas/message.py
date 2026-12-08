"""
app/schemas/message.py
Pydantic v2 schemas for bidirectional SMS patient communication.
"""
from __future__ import annotations

from datetime import datetime
import re
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.common import UTCDatetime
from app.utils.phone import normalize_phone_e164
from app.utils.sms_encoding import plan_sms_segments

_SLOT_ONLY_ID_PATTERN = re.compile(
    r"^(?:sim[_-]?)?(?:slot|idx|index|sm)?[_-]?\d{1,3}$", re.IGNORECASE
)


def _clean_phone(v: Optional[str]) -> Optional[str]:
    return normalize_phone_e164(v, strict=True)


# ---------------------------------------------------------------------------
# Doctor-facing Schemas
# ---------------------------------------------------------------------------

class OutgoingMessageCreate(BaseModel):
    """Payload sent by a doctor on the web portal to queue an outgoing SMS."""

    body: str = Field(
        ...,
        min_length=1,
        max_length=1600,
        description="Text message body to transmit via SIM800L SMS.",
    )
    recipient_phone: Optional[str] = Field(
        None,
        max_length=32,
        description="Optional override recipient phone; defaults to patient's registered phone_number.",
    )
    device_id: Optional[int] = Field(
        None,
        description="Optional target device DB PK (auto-resolved from patient's assigned device if omitted).",
    )
    idempotency_key: Optional[str] = Field(
        None,
        max_length=128,
        description="Client-generated UUID/token to prevent duplicate SMS queuing on double-click or retry.",
    )

    @field_validator("body")
    @classmethod
    def validate_body(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("Message body cannot be empty or whitespace.")
        plan_sms_segments(stripped)
        return stripped

    @field_validator("recipient_phone", mode="before")
    @classmethod
    def normalize_recipient(cls, v: Optional[str]) -> Optional[str]:
        return _clean_phone(v)


class MessageSegmentPublic(BaseModel):
    """Structured per-segment delivery telemetry for outgoing SMS."""

    model_config = {"from_attributes": True}

    id: int
    segment_index: int
    total_segments: int
    encoding: str
    concat_ref: Optional[int] = None
    state: str
    sms_reference: Optional[str] = None
    delivery_confirmed: bool = False
    cds_status_code: Optional[int] = None
    cds_raw_timestamp: Optional[str] = None
    retry_count: int = 0
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    submitted_at: Optional[UTCDatetime] = None
    accepted_at: Optional[UTCDatetime] = None
    delivered_at: Optional[UTCDatetime] = None
    failed_at: Optional[UTCDatetime] = None


class PatientMessagePublic(BaseModel):
    """Full message representation returned to the doctor web portal."""

    model_config = {"from_attributes": True}

    id: int
    message_uid: str
    patient_id: int
    patient_code: Optional[str] = None
    patient_name: Optional[str] = None
    device_id: Optional[int] = None
    device_code: Optional[str] = None
    doctor_id: Optional[int] = None
    doctor_name: Optional[str] = None
    reviewed_by_doctor_id: Optional[int] = None
    reviewed_by_doctor_name: Optional[str] = None

    direction: Literal["INCOMING", "OUTGOING"]
    body: str
    sender_name: Optional[str] = None
    sender_phone: Optional[str] = None
    raw_sender_phone: Optional[str] = None
    recipient_name: Optional[str] = None
    recipient_phone: Optional[str] = None

    status: str
    sms_reference: Optional[str] = None
    sms_encoding: Optional[str] = None
    concat_ref: Optional[int] = None
    total_segments: int = 1
    segments_accepted: int = 0
    segments_delivered: int = 0
    segments_uncertain: int = 0
    segments_failed: int = 0
    has_partial_acceptance: bool = False
    has_partial_delivery: bool = False
    has_partial_transmission: bool = False
    retry_eligible_segments: List[int] = Field(default_factory=list)
    uncertain_segments: List[int] = Field(default_factory=list)
    segments: List[MessageSegmentPublic] = Field(default_factory=list)
    delivery_confirmed: bool = False
    device_acknowledged: bool = False
    retry_count: int = 0
    lease_expires_at: Optional[UTCDatetime] = None
    lease_token: Optional[str] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    external_message_id: Optional[str] = None
    sender_phone_matches_patient: Optional[bool] = None
    patient_phone_verified: bool = False
    sender_trust_level: Optional[str] = None
    caller_id_advisory: Optional[str] = None

    created_at: UTCDatetime
    updated_at: UTCDatetime
    retrieved_at: Optional[UTCDatetime] = None
    device_acknowledged_at: Optional[UTCDatetime] = None
    sent_to_modem_at: Optional[UTCDatetime] = None
    network_accepted_at: Optional[UTCDatetime] = None
    delivered_at: Optional[UTCDatetime] = None
    failed_at: Optional[UTCDatetime] = None
    received_at: Optional[UTCDatetime] = None
    reviewed_at: Optional[UTCDatetime] = None


class PaginatedMessages(BaseModel):
    """Paginated message history response."""

    items: List[PatientMessagePublic]
    total: int
    unread_count: int = 0
    page: int
    size: int


class PatientConversationSummary(BaseModel):
    """Summary row for the patient list in PATIENT COMMUNICATION."""

    patient_db_id: int
    patient_id: str
    full_name: str
    phone_number: Optional[str] = None
    phone_verified: bool = False
    phone_verification_method: Optional[str] = None
    phone_verified_at: Optional[UTCDatetime] = None
    device_db_id: Optional[int] = None
    device_id: Optional[str] = None
    sim_phone_number: Optional[str] = None
    device_is_active: bool = False
    device_last_seen: Optional[UTCDatetime] = None

    unread_count: int = 0
    total_messages: int = 0
    pending_outgoing_count: int = 0
    uncertain_outgoing_count: int = 0
    failed_outgoing_count: int = 0

    last_message_uid: Optional[str] = None
    last_message_direction: Optional[str] = None
    last_message_body: Optional[str] = None
    last_message_status: Optional[str] = None
    last_message_at: Optional[UTCDatetime] = None


class UnreadCountResponse(BaseModel):
    unread_count: int


# ---------------------------------------------------------------------------
# ESP32 + SIM800L GPRS Device-Facing Schemas
# ---------------------------------------------------------------------------

class DevicePendingOutgoingItem(BaseModel):
    """Compact outgoing SMS item optimized for ESP32 RAM and PDU-mode AT+CMGS."""

    id: int
    message_uid: str
    patient_id: str
    recipient_phone: str
    body: str
    status: str
    created_at: datetime
    lease_expires_at: Optional[datetime] = None
    lease_token: Optional[str] = None
    sms_encoding: Optional[str] = None
    concat_ref: Optional[int] = None
    total_segments: int = 1
    retry_segment_indices: List[int] = Field(default_factory=list)
    segments: List[MessageSegmentPublic] = Field(default_factory=list)


class DevicePendingMessagesResponse(BaseModel):
    """Response returned when ESP32 polls for pending outgoing SMS messages."""

    device_id: str
    patient_id: str
    count: int
    messages: List[DevicePendingOutgoingItem]


class DeviceRetrievalAckRequest(BaseModel):
    """
    Optional request payload sent by ESP32 when confirming retrieval of an outgoing SMS.
    ESP32 must persist complete message_uid + recipient_phone + body in NVS and verify
    the write BEFORE calling /acknowledge.
    """

    lease_seconds: int = Field(
        300,
        ge=30,
        le=3600,
        description="Lease duration (seconds) before an uncompleted QUEUED message becomes reclaimable via /resume.",
    )
    local_persisted_verified: bool = Field(
        True,
        description="Must be True: indicates ESP32 wrote the full message to NVS and verified readback before ACKing.",
    )
    lease_token: Optional[str] = Field(
        None,
        max_length=64,
        description="Optional lease token; if supplied on retry and mismatched/superseded, request is rejected.",
    )


class DeviceRetrievalAckResponse(BaseModel):
    """Response returned when ESP32 confirms it has saved/queued an outgoing SMS."""

    status: str = "acknowledged"  # acknowledged | already_acknowledged
    message_uid: str
    message_id: int
    delivery_status: str
    device_acknowledged: bool = True
    device_acknowledged_at: datetime
    lease_expires_at: Optional[datetime] = None
    lease_token: Optional[str] = None


class DeviceResumeMessagesRequest(BaseModel):
    """
    Payload sent by ESP32 on boot/reconnect to recover QUEUED messages safely without
    re-transmitting SENT_TO_MODEM or NETWORK_ACCEPTED items.
    """

    local_message_uids: List[str] = Field(
        default_factory=list,
        max_length=50,
        description="Outgoing message_uids present in NVS that did not yet begin AT+CMGS submission.",
    )
    modem_submitting_uids: List[str] = Field(
        default_factory=list,
        max_length=50,
        description=(
            "Outgoing message_uids whose local NVS state already reached MODEM_SUBMITTING. "
            "Excluded from resumed_items, lease tokens preserved unrotated, and handled as non-resendable."
        ),
    )
    include_expired_leases: bool = Field(
        True,
        description="Whether to also reclaim QUEUED messages for this device whose lease has expired.",
    )
    lease_seconds: int = Field(
        300,
        ge=30,
        le=3600,
        description="New lease duration granted for recovered QUEUED messages.",
    )


class DeviceResumeMessagesResponse(BaseModel):
    """Recovered QUEUED messages plus non-resendable SENT_TO_MODEM warnings."""

    device_id: str
    patient_id: str
    count: int
    messages: List[DevicePendingOutgoingItem]
    non_resendable_in_flight_uids: List[str] = Field(
        default_factory=list,
        description="SENT_TO_MODEM message_uids not safe to auto-resend; reconcile NVS or report DELIVERY_UNCERTAIN.",
    )


class DeviceSegmentResultUpdate(BaseModel):
    """Structured per-segment state update reported by ESP32."""

    segment_index: int = Field(..., ge=1, le=24)
    total_segments: Optional[int] = Field(None, ge=1, le=24)
    encoding: Optional[Literal["GSM7", "UCS2"]] = None
    concat_ref: Optional[int] = Field(None, ge=0, le=255)
    state: Literal[
        "UNSENT",
        "MODEM_SUBMITTING",
        "NETWORK_ACCEPTED",
        "DELIVERED",
        "DELIVERY_UNCERTAIN",
        "FAILED",
    ]
    sms_reference: Optional[str] = Field(None, max_length=32)
    delivery_confirmed: bool = False
    cds_status_code: Optional[int] = Field(None, ge=0, le=255)
    cds_raw_timestamp: Optional[str] = Field(None, max_length=48)
    cds_timestamp: Optional[datetime] = None
    error_code: Optional[str] = Field(None, max_length=64)
    error_message: Optional[str] = Field(None, max_length=512)


class DeviceSmsResultRequest(BaseModel):
    """
    Payload sent by ESP32 reporting SIM800L transmission lifecycle updates.
    Aggregate counters and partial-transmission status are always computed server-side
    from validated segment records (never blindly accepted from device input).
    """

    status: Literal[
        "SENT_TO_MODEM",
        "NETWORK_ACCEPTED",
        "DELIVERED",
        "DELIVERY_UNCERTAIN",
        "FAILED",
    ]
    lease_token: Optional[str] = Field(
        None,
        max_length=64,
        description="Active lease token from /acknowledge or /resume. Stale or superseded tokens are rejected (409).",
    )
    sms_reference: Optional[str] = Field(
        None,
        max_length=128,
        description="SIM800L GSM message reference returned by +CMGS:<mr> or comma-joined MRs.",
    )
    sms_encoding: Optional[Literal["GSM7", "UCS2"]] = None
    concat_ref: Optional[int] = Field(None, ge=0, le=255)
    total_segments: Optional[int] = Field(None, ge=1, le=24)
    segment_update: Optional[DeviceSegmentResultUpdate] = None
    segments: Optional[List[DeviceSegmentResultUpdate]] = Field(None, max_length=24)
    delivery_confirmed: bool = Field(
        False,
        description="MUST be true when reporting DELIVERED (confirmed via actual GSM +CDS status report).",
    )
    cds_status_code: Optional[int] = Field(None, ge=0, le=255)
    cds_raw_timestamp: Optional[str] = Field(None, max_length=48)
    error_code: Optional[str] = Field(
        None,
        max_length=64,
        description="Modem / GSM error code (e.g. CMS_304, MODEM_TIMEOUT, NO_CARRIER).",
    )
    error_message: Optional[str] = Field(
        None,
        max_length=512,
        description="Human-readable failure diagnostics.",
    )
    retry_count: Optional[int] = Field(None, ge=0, le=100)


class DeviceSmsResultResponse(BaseModel):
    """Acknowledgement returned to ESP32 after recording SMS transmission status."""

    status: str = "updated"
    message_uid: str
    message_id: int
    delivery_status: str
    sms_reference: Optional[str] = None
    sms_encoding: Optional[str] = None
    concat_ref: Optional[int] = None
    total_segments: int = 1
    segments_accepted: int = 0
    segments_delivered: int = 0
    has_partial_transmission: bool = False
    segments: List[MessageSegmentPublic] = Field(default_factory=list)
    delivery_confirmed: bool = False
    updated_at: datetime


class DeviceDeliveryReportRequest(BaseModel):
    """
    Payload sent by ESP32 when SIM800L emits a GSM +CDS delivery report PDU.
    Any matched_message_uid / matched_segment_index / concat_ref fields are treated
    strictly as non-authoritative hints; backend independently verifies device,
    recipient_phone, MR, segment state, and causal timestamp bounds.
    """

    sms_reference: str = Field(..., min_length=1, max_length=32)
    recipient_phone: str = Field(..., min_length=3, max_length=32)
    cds_status_code: int = Field(..., ge=0, le=255)
    cds_timestamp: Optional[datetime] = None
    cds_raw_timestamp: Optional[str] = Field(None, max_length=48)
    matched_message_uid: Optional[str] = Field(None, max_length=64)
    matched_segment_index: Optional[int] = Field(None, ge=1, le=24)
    concat_ref: Optional[int] = Field(None, ge=0, le=255)


class DeviceDeliveryReportResponse(BaseModel):
    """Result of multi-criteria +CDS segment disambiguation."""

    matched: bool
    ambiguous: bool = False
    candidate_count: int = 0
    message_uid: Optional[str] = None
    segment_index: Optional[int] = None
    segment_state: Optional[str] = None
    delivery_status: Optional[str] = None
    segments_accepted: Optional[int] = None
    segments_delivered: Optional[int] = None
    total_segments: Optional[int] = None
    delivery_confirmed: bool = False
    detail: str


class RetryOutgoingMessageRequest(BaseModel):
    """Explicit doctor options when retrying a FAILED or DELIVERY_UNCERTAIN SMS."""

    confirm_uncertain_resend: Optional[bool] = Field(
        None,
        description="Must be True to resend DELIVERY_UNCERTAIN segments after doctor confirms with patient.",
    )
    retry_failed_segments: bool = True
    retry_unsent_segments: bool = True


class DeviceIncomingSmsRequest(BaseModel):
    """
    Payload sent by ESP32 when SIM800L receives an incoming SMS from the patient.
    """

    external_message_id: Optional[str] = Field(
        None,
        min_length=1,
        max_length=128,
        description=(
            "Stable deterministic ID built from modem metadata (sender + modem timestamp + body digest). "
            "Never pass a SIM storage slot number alone."
        ),
    )
    patient_id: Optional[str] = Field(
        None,
        max_length=64,
        description="Optional patient identifier; if supplied, strictly validated against the authenticated device registration.",
    )
    sender_phone: str = Field(
        ...,
        min_length=3,
        max_length=32,
        description="Sender phone number parsed from SIM800L +CMGR / +CMGL response.",
    )
    recipient_phone: Optional[str] = Field(
        None,
        max_length=32,
        description="SIM800L SIM phone number (defaults to device.sim_phone_number if omitted).",
    )
    body: str = Field(
        ...,
        min_length=1,
        max_length=1600,
        description="SMS text content received from patient.",
    )
    received_at: Optional[datetime] = Field(
        None,
        description="UTC timestamp parsed from GSM SMSC header (+CMGR); required if external_message_id omitted.",
    )
    raw_modem_timestamp: Optional[str] = Field(
        None,
        max_length=64,
        description="Original GSM SMSC SCTS timestamp string from modem (e.g. '26/11/27,11:15:30+24').",
    )
    service_center: Optional[str] = Field(
        None,
        max_length=32,
        description="Optional SMSC address reported by +CSDH=1.",
    )
    multipart_ref: Optional[str] = Field(
        None,
        max_length=64,
        description="Optional UDH concatenated SMS reference/segment identifier.",
    )
    sms_reference: Optional[str] = Field(
        None,
        max_length=128,
        description="Optional diagnostic SIM slot or SMS reference identifier.",
    )

    @field_validator("external_message_id", mode="before")
    @classmethod
    def validate_external_message_id(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip()
        if not cleaned:
            return None
        if _SLOT_ONLY_ID_PATTERN.match(cleaned):
            raise ValueError(
                "external_message_id cannot be a SIM storage slot number alone (e.g. '3' or 'SLOT_3'); "
                "include stable modem metadata such as sender, timestamp, and content digest."
            )
        return cleaned

    @field_validator("body")
    @classmethod
    def clean_body(cls, v: str) -> str:
        # Check non-empty; outer trimming runs in model_validator only for single-part SMS
        # so multi-part boundary whitespace is preserved across concatenated segments.
        if not v or not v.strip():
            raise ValueError("Incoming SMS body cannot be empty.")
        return v

    @model_validator(mode="after")
    def require_identity_metadata(self) -> "DeviceIncomingSmsRequest":
        if not self.external_message_id and self.received_at is None and not self.raw_modem_timestamp:
            raise ValueError(
                "Provide external_message_id or modem timestamp metadata (received_at / raw_modem_timestamp)."
            )
        if not (self.multipart_ref and self.multipart_ref.strip()):
            self.body = self.body.strip()
        return self

    @field_validator("sender_phone", mode="before")
    @classmethod
    def preserve_raw_sender_phone(cls, v: object) -> object:
        # Preserve original modem-reported sender string verbatim (only trim outer spaces)
        # so raw_sender_phone captures exact modem caller ID while service normalizes to E.164.
        if isinstance(v, str):
            return v.strip()
        return v

    @field_validator("recipient_phone", mode="before")
    @classmethod
    def clean_recipient_phone(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        return normalize_phone_e164(v, strict=False)


class DeviceIncomingSmsResponse(BaseModel):
    """Response returned to ESP32 after uploading a patient's incoming SMS."""

    status: Literal["received", "duplicate"]
    accepted: bool
    is_duplicate: bool = False
    id: int
    message_uid: str
    patient_id: str
    device_id: str
    received_at: UTCDatetime
    total_segments: int = 1
    segments_received: int = 1
    reassembly_complete: bool = True
