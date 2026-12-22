"""
app/models/message.py
Bidirectional SMS Patient Communication ORM model (ESP32 + SIM800L GPRS <-> FastAPI <-> Doctor Portal).
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.device import Device
    from app.models.doctor import DoctorUser
    from app.models.patient import Patient


class MessageDirection(str, Enum):
    INCOMING = "INCOMING"
    OUTGOING = "OUTGOING"


class MessageStatus(str, Enum):
    PENDING = "PENDING"
    PARTIAL_RETRY = "PARTIAL_RETRY"
    QUEUED = "QUEUED"
    SENT_TO_MODEM = "SENT_TO_MODEM"
    NETWORK_ACCEPTED = "NETWORK_ACCEPTED"
    DELIVERED = "DELIVERED"
    DELIVERY_UNCERTAIN = "DELIVERY_UNCERTAIN"
    FAILED = "FAILED"
    RECEIVED = "RECEIVED"
    READ_BY_DOCTOR = "READ_BY_DOCTOR"


class SegmentStatus(str, Enum):
    UNSENT = "UNSENT"
    MODEM_SUBMITTING = "MODEM_SUBMITTING"
    NETWORK_ACCEPTED = "NETWORK_ACCEPTED"
    DELIVERED = "DELIVERED"
    DELIVERY_UNCERTAIN = "DELIVERY_UNCERTAIN"
    FAILED = "FAILED"


class PatientMessage(TimestampMixin, Base):
    """
    Represents a bidirectional SMS message exchanged between an attending doctor
    and a monitored patient via a registered ESP32 + SIM800L GSM/GPRS edge device.
    """

    __tablename__ = "patient_messages"
    __table_args__ = (
        UniqueConstraint(
            "device_id",
            "direction",
            "idempotency_key",
            name="uq_msg_device_dir_idemp",
        ),
        UniqueConstraint(
            "patient_id",
            "direction",
            "idempotency_key",
            name="uq_msg_patient_dir_idemp",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    message_uid: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )

    patient_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("patients.id", ondelete="CASCADE"), nullable=False, index=True
    )
    device_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("devices.id", ondelete="SET NULL"), nullable=True, index=True
    )
    doctor_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("doctor_users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    reviewed_by_doctor_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("doctor_users.id", ondelete="SET NULL"), nullable=True
    )

    # Direction: INCOMING (Patient -> Doctor) | OUTGOING (Doctor -> Patient)
    direction: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)

    # Participant metadata (sender_phone/recipient_phone normalized to E.164 where possible;
    # raw_sender_phone preserves original modem-reported sender string verbatim for audit)
    sender_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    sender_phone: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    raw_sender_phone: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    recipient_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    recipient_phone: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)

    # Lifecycle & carrier status
    status: Mapped[str] = mapped_column(
        String(32), default=MessageStatus.PENDING.value, nullable=False, index=True
    )
    sms_reference: Mapped[Optional[str]] = mapped_column(
        String(128), nullable=True, index=True
    )
    sms_encoding: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    concat_ref: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    total_segments: Mapped[int] = mapped_column(
        Integer, default=1, server_default="1", nullable=False
    )
    segments_accepted: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    segments_delivered: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    delivery_confirmed: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    device_acknowledged: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    lease_expires_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    lease_token: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)

    # Error diagnostics (when status == FAILED)
    error_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Idempotency & external tracking
    idempotency_key: Mapped[Optional[str]] = mapped_column(
        String(128), nullable=True, index=True
    )
    external_message_id: Mapped[Optional[str]] = mapped_column(
        String(128), nullable=True, index=True
    )
    sender_phone_matches_patient: Mapped[Optional[bool]] = mapped_column(
        Boolean, nullable=True
    )

    # Lifecycle timestamps
    retrieved_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    device_acknowledged_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    sent_to_modem_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    network_accepted_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    delivered_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    failed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    received_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Relationships (noload by default; load explicitly with selectinload where needed)
    patient: Mapped["Patient"] = relationship(
        "Patient",
        back_populates="messages",
        lazy="noload",
    )
    device: Mapped[Optional["Device"]] = relationship(
        "Device",
        back_populates="messages",
        lazy="noload",
    )
    doctor: Mapped[Optional["DoctorUser"]] = relationship(
        "DoctorUser",
        foreign_keys=[doctor_id],
        lazy="noload",
    )
    reviewed_by_doctor: Mapped[Optional["DoctorUser"]] = relationship(
        "DoctorUser",
        foreign_keys=[reviewed_by_doctor_id],
        lazy="noload",
    )
    segments: Mapped[List["MessageSegment"]] = relationship(
        "MessageSegment",
        back_populates="message",
        cascade="all, delete-orphan",
        order_by="MessageSegment.segment_index",
        lazy="noload",
    )

    def __repr__(self) -> str:
        return (
            f"<PatientMessage id={self.id} uid={self.message_uid!r}"
            f" dir={self.direction} status={self.status!r}>"
        )


class MessageSegment(TimestampMixin, Base):
    """
    Structured per-segment tracking for single-part or PDU concatenated outgoing SMS.
    Aggregate counters and partial-transmission state on PatientMessage are always
    derived server-side from these validated rows.
    """

    __tablename__ = "patient_message_segments"
    __table_args__ = (
        UniqueConstraint(
            "message_id",
            "segment_index",
            name="uq_msg_segment_idx",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    message_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("patient_messages.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    segment_index: Mapped[int] = mapped_column(Integer, nullable=False)
    total_segments: Mapped[int] = mapped_column(Integer, nullable=False)
    encoding: Mapped[str] = mapped_column(String(16), nullable=False)
    concat_ref: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    state: Mapped[str] = mapped_column(
        String(32), default=SegmentStatus.UNSENT.value, nullable=False, index=True
    )
    sms_reference: Mapped[Optional[str]] = mapped_column(
        String(32), nullable=True, index=True
    )
    delivery_confirmed: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    cds_status_code: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    cds_raw_timestamp: Mapped[Optional[str]] = mapped_column(String(48), nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    external_message_id: Mapped[Optional[str]] = mapped_column(
        String(128), nullable=True, index=True
    )
    segment_body: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    submitted_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    accepted_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    delivered_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    failed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    message: Mapped["PatientMessage"] = relationship(
        "PatientMessage",
        back_populates="segments",
    )

    def __repr__(self) -> str:
        return (
            f"<MessageSegment msg_id={self.message_id} part={self.segment_index}/{self.total_segments}"
            f" state={self.state!r} mr={self.sms_reference!r}>"
        )
