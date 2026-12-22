"""
app/models/patient.py
Patient ORM model.
"""
from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import Boolean, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.audit import DoctorNote
    from app.models.device import Device
    from app.models.ecg import ECGSession
    from app.models.message import PatientMessage
    from app.models.prescription import Prescription
    from app.models.vitals import VitalReading


class Patient(TimestampMixin, Base):
    """Represents a monitored patient."""

    __tablename__ = "patients"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    patient_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    age: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    phone_number: Mapped[Optional[str]] = mapped_column(
        String(32), nullable=True, index=True
    )
    phone_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    phone_verified_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    phone_verified_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    phone_verification_method: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True
    )
    phone_verification_code_hash: Mapped[Optional[str]] = mapped_column(
        String(128), nullable=True
    )
    phone_verification_requested_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    phone_verification_expires_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    portal_pin_hash: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # Relationships (noload by default; load explicitly with selectinload where needed
    # to prevent cascading egress spikes across vitals and ECG waveform blobs)
    devices: Mapped[List["Device"]] = relationship(
        "Device",
        back_populates="patient",
        cascade="all, delete-orphan",
        lazy="noload",
    )
    vital_readings: Mapped[List["VitalReading"]] = relationship(
        "VitalReading",
        back_populates="patient",
        cascade="all, delete-orphan",
        lazy="noload",
    )
    ecg_sessions: Mapped[List["ECGSession"]] = relationship(
        "ECGSession",
        back_populates="patient",
        cascade="all, delete-orphan",
        lazy="noload",
    )
    doctor_notes: Mapped[List["DoctorNote"]] = relationship(
        "DoctorNote",
        back_populates="patient",
        cascade="all, delete-orphan",
        lazy="noload",
    )
    prescriptions: Mapped[List["Prescription"]] = relationship(
        "Prescription",
        back_populates="patient",
        cascade="all, delete-orphan",
        lazy="noload",
    )
    messages: Mapped[List["PatientMessage"]] = relationship(
        "PatientMessage",
        back_populates="patient",
        cascade="all, delete-orphan",
        lazy="noload",
    )

    @property
    def device(self) -> Optional["Device"]:
        """Return the active (or single registered) hardware device bound to this patient."""
        if not self.devices:
            return None
        for d in self.devices:
            if d.is_active:
                return d
        return self.devices[0]

    # Backwards compatibility property
    @property
    def ecg_recordings(self) -> List["ECGSession"]:
        return self.ecg_sessions

    @property
    def has_portal_pin(self) -> bool:
        return bool(self.portal_pin_hash)

    @property
    def latest_vital(self):
        return getattr(self, "_latest_vital", None)

    def __repr__(self) -> str:
        return f"<Patient id={self.id} patient_id={self.patient_id!r}>"
