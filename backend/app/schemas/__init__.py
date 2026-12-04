"""
app/schemas/__init__.py
Convenience re-exports for all Pydantic schemas.
"""
from app.schemas.auth import DoctorUserPublic, LoginRequest, TokenResponse
from app.schemas.dashboard import DashboardStats, RecentEvent
from app.schemas.device import (
    DeviceCreate,
    DevicePublic,
    DeviceRegisterResponse,
    DeviceUpdate,
)
from app.schemas.ecg import ECGBatchPublic, ECGRecordingPublic, ECGSamplesResponse
from app.schemas.ingest import IngestPayload, IngestResponse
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
    DeviceSegmentResultUpdate,
    DeviceSmsResultRequest,
    DeviceSmsResultResponse,
    MessageSegmentPublic,
    OutgoingMessageCreate,
    PaginatedMessages,
    PatientConversationSummary,
    PatientMessagePublic,
    RetryOutgoingMessageRequest,
)
from app.schemas.patient import (
    PatientCreate,
    PatientPhoneVerificationResponse,
    PatientPhoneVerifyRequest,
    PatientPublic,
    PatientUpdate,
    PatientWithDevice,
)
from app.schemas.vitals import VitalReadingPublic

__all__ = [
    # auth
    "LoginRequest",
    "TokenResponse",
    "DoctorUserPublic",
    # dashboard
    "DashboardStats",
    "RecentEvent",
    # device
    "DeviceCreate",
    "DeviceUpdate",
    "DevicePublic",
    "DeviceRegisterResponse",
    # ecg
    "ECGRecordingPublic",
    "ECGSamplesResponse",
    "ECGBatchPublic",
    # ingest
    "IngestPayload",
    "IngestResponse",
    # patient
    "PatientCreate",
    "PatientUpdate",
    "PatientPublic",
    "PatientWithDevice",
    # vitals
    "VitalReadingPublic",
]
