"""
app/api/v1/endpoints/dashboard.py
Main dashboard statistics and system event feed.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_db
from app.models.audit import AuditEvent
from app.models.device import Device
from app.models.doctor import DoctorUser
from app.models.ecg import ECGRecording
from app.models.patient import Patient
from app.models.vitals import DeviceUpload
from app.schemas.dashboard import DashboardStats, RecentEvent
from app.security.auth import get_current_active_doctor

router = APIRouter(prefix="/dashboard", tags=["Dashboard"])


@router.get("/stats", response_model=DashboardStats)
async def get_dashboard_statistics(
    db: AsyncSession = Depends(get_db),
    _: DoctorUser = Depends(get_current_active_doctor),
) -> DashboardStats:
    """
    Compute real-time dashboard statistics strictly from database state.
    Calculates active devices (last seen within 10 minutes), 24h upload volume,
    and recent system events.
    """
    now = datetime.now(timezone.utc)
    active_cutoff = now - timedelta(minutes=10)
    cutoff_24h = now - timedelta(hours=24)

    # Combine all aggregate counters into a single SQL round-trip
    counts_stmt = select(
        select(func.count())
        .select_from(Patient)
        .where(Patient.is_archived.is_(False))
        .scalar_subquery()
        .label("total_patients"),
        select(func.count())
        .select_from(Device)
        .scalar_subquery()
        .label("total_devices"),
        select(func.count())
        .select_from(Device)
        .where(Device.last_seen >= active_cutoff)
        .scalar_subquery()
        .label("active_devices"),
        select(func.count())
        .select_from(DeviceUpload)
        .where(DeviceUpload.received_at >= cutoff_24h)
        .scalar_subquery()
        .label("latest_uploads_count"),
        select(func.count())
        .select_from(ECGRecording)
        .where(ECGRecording.started_at >= cutoff_24h)
        .scalar_subquery()
        .label("recent_ecg_count"),
        select(func.count())
        .select_from(AuditEvent)
        .where(
            AuditEvent.event_type.in_(["ingest_error", "auth_failed"]),
            AuditEvent.created_at >= cutoff_24h,
        )
        .scalar_subquery()
        .label("ingestion_errors"),
    )
    counts_row = (await db.execute(counts_stmt)).one()
    total_patients = int(counts_row.total_patients or 0)
    total_devices = int(counts_row.total_devices or 0)
    active_devices = int(counts_row.active_devices or 0)
    latest_uploads_count = int(counts_row.latest_uploads_count or 0)
    recent_ecg_count = int(counts_row.recent_ecg_count or 0)
    ingestion_errors = int(counts_row.ingestion_errors or 0)

    # Recent 20 audit events
    events_res = await db.execute(
        select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(20)
    )
    audit_rows = events_res.scalars().all()

    recent_events = [
        RecentEvent(
            event_type=e.event_type,
            actor_type=e.actor_type,
            actor_id=e.actor_id,
            detail=e.detail,
            created_at=e.created_at,
        )
        for e in audit_rows
    ]

    return DashboardStats(
        total_patients=total_patients,
        total_devices=total_devices,
        active_devices=active_devices,
        latest_uploads_count=latest_uploads_count,
        recent_ecg_count=recent_ecg_count,
        recent_events=recent_events,
        ingestion_errors=ingestion_errors,
    )
