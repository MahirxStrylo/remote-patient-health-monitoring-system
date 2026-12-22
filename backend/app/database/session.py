"""
app/database/session.py
Async SQLAlchemy engine, session factory, and FastAPI dependency.
"""
from __future__ import annotations

from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import settings
from app.core.logging import get_logger

log = get_logger(__name__)

# ---------------------------------------------------------------------------
# Engine (Dual SQLite & PostgreSQL support)
# ---------------------------------------------------------------------------
_is_sqlite = settings.DATABASE_URL.startswith("sqlite")

_engine_kwargs: dict[str, object] = {
    "echo": False,
    "future": True,
}

if _is_sqlite:
    _engine_kwargs["connect_args"] = {"check_same_thread": False}
else:
    # Cloud PostgreSQL (Neon, Render, Supabase) connection pooling
    # Keep pool compact to minimize idle connection overhead on free-tier Postgres
    _engine_kwargs["pool_pre_ping"] = True
    _engine_kwargs["pool_size"] = 5
    _engine_kwargs["max_overflow"] = 5
    _engine_kwargs["pool_recycle"] = 300

async_engine = create_async_engine(
    settings.DATABASE_URL,
    **_engine_kwargs,
)

# ---------------------------------------------------------------------------
# Session factory
# ---------------------------------------------------------------------------
AsyncSessionLocal: async_sessionmaker[AsyncSession] = async_sessionmaker(
    bind=async_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=True,
    autocommit=False,
)


# ---------------------------------------------------------------------------
# FastAPI dependency
# ---------------------------------------------------------------------------
async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    Yield an ``AsyncSession`` for the duration of a single request.

    Usage in a route::

        async def my_route(db: AsyncSession = Depends(get_db)):
            ...
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


# ---------------------------------------------------------------------------
# Non-destructive Schema Evolution Helper (SQLite & PostgreSQL)
# ---------------------------------------------------------------------------
def _ensure_sms_columns_sync(conn) -> None:  # type: ignore[no-untyped-def]
    """
    Safely add additive columns introduced for bidirectional SMS communication
    without dropping, recreating, or modifying existing tables/rows.
    Compatible with both SQLite and PostgreSQL.
    """
    from sqlalchemy import inspect, text

    inspector = inspect(conn)
    existing_tables = set(inspector.get_table_names())

    if "patients" in existing_tables:
        patient_cols = {col["name"] for col in inspector.get_columns("patients")}
        if "phone_number" not in patient_cols:
            conn.execute(text("ALTER TABLE patients ADD COLUMN phone_number VARCHAR(32)"))
            conn.execute(
                text("CREATE INDEX IF NOT EXISTS ix_patients_phone_number ON patients (phone_number)")
            )
        if "phone_verified" not in patient_cols:
            conn.execute(
                text("ALTER TABLE patients ADD COLUMN phone_verified BOOLEAN NOT NULL DEFAULT FALSE")
            )
        if "phone_verified_at" not in patient_cols:
            conn.execute(
                text("ALTER TABLE patients ADD COLUMN phone_verified_at TIMESTAMP WITH TIME ZONE")
            )
        if "phone_verified_by" not in patient_cols:
            conn.execute(
                text("ALTER TABLE patients ADD COLUMN phone_verified_by VARCHAR(64)")
            )
        if "phone_verification_method" not in patient_cols:
            conn.execute(
                text("ALTER TABLE patients ADD COLUMN phone_verification_method VARCHAR(64)")
            )
        if "phone_verification_code_hash" not in patient_cols:
            conn.execute(
                text("ALTER TABLE patients ADD COLUMN phone_verification_code_hash VARCHAR(128)")
            )
        if "phone_verification_requested_at" not in patient_cols:
            conn.execute(
                text("ALTER TABLE patients ADD COLUMN phone_verification_requested_at TIMESTAMP WITH TIME ZONE")
            )
        if "phone_verification_expires_at" not in patient_cols:
            conn.execute(
                text("ALTER TABLE patients ADD COLUMN phone_verification_expires_at TIMESTAMP WITH TIME ZONE")
            )
        if "portal_pin_hash" not in patient_cols:
            conn.execute(
                text("ALTER TABLE patients ADD COLUMN portal_pin_hash VARCHAR(255)")
            )

    if "devices" in existing_tables:
        device_cols = {col["name"] for col in inspector.get_columns("devices")}
        if "sim_phone_number" not in device_cols:
            conn.execute(text("ALTER TABLE devices ADD COLUMN sim_phone_number VARCHAR(32)"))
        device_indexes = {ix["name"] for ix in inspector.get_indexes("devices")}
        if "uq_devices_single_patient_assignment" not in device_indexes:
            dup_count = conn.execute(
                text(
                    "SELECT COUNT(*) FROM ("
                    "SELECT patient_id FROM devices "
                    "WHERE patient_id IS NOT NULL "
                    "GROUP BY patient_id HAVING COUNT(*) > 1"
                    ") dup"
                )
            ).scalar()
            if not dup_count:
                conn.execute(
                    text(
                        "CREATE UNIQUE INDEX IF NOT EXISTS uq_devices_single_patient_assignment "
                        "ON devices (patient_id) WHERE patient_id IS NOT NULL"
                    )
                )

    if "patient_messages" in existing_tables:
        msg_cols = {col["name"] for col in inspector.get_columns("patient_messages")}
        if "lease_expires_at" not in msg_cols:
            conn.execute(
                text("ALTER TABLE patient_messages ADD COLUMN lease_expires_at TIMESTAMP WITH TIME ZONE")
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_patient_messages_lease_expires_at "
                    "ON patient_messages (lease_expires_at)"
                )
            )
        if "lease_token" not in msg_cols:
            conn.execute(
                text("ALTER TABLE patient_messages ADD COLUMN lease_token VARCHAR(64)")
            )
        if "raw_sender_phone" not in msg_cols:
            conn.execute(
                text("ALTER TABLE patient_messages ADD COLUMN raw_sender_phone VARCHAR(64)")
            )
        if "sms_encoding" not in msg_cols:
            conn.execute(
                text("ALTER TABLE patient_messages ADD COLUMN sms_encoding VARCHAR(16)")
            )
        if "concat_ref" not in msg_cols:
            conn.execute(
                text("ALTER TABLE patient_messages ADD COLUMN concat_ref INTEGER")
            )
        if "total_segments" not in msg_cols:
            conn.execute(
                text("ALTER TABLE patient_messages ADD COLUMN total_segments INTEGER NOT NULL DEFAULT 1")
            )
        if "segments_accepted" not in msg_cols:
            conn.execute(
                text("ALTER TABLE patient_messages ADD COLUMN segments_accepted INTEGER NOT NULL DEFAULT 0")
            )
        if "segments_delivered" not in msg_cols:
            conn.execute(
                text("ALTER TABLE patient_messages ADD COLUMN segments_delivered INTEGER NOT NULL DEFAULT 0")
            )

    if "patient_message_segments" in existing_tables:
        seg_cols = {col["name"] for col in inspector.get_columns("patient_message_segments")}
        if "external_message_id" not in seg_cols:
            conn.execute(
                text("ALTER TABLE patient_message_segments ADD COLUMN external_message_id VARCHAR(128)")
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_patient_message_segments_external_message_id "
                    "ON patient_message_segments (external_message_id)"
                )
            )
        if "segment_body" not in seg_cols:
            conn.execute(
                text("ALTER TABLE patient_message_segments ADD COLUMN segment_body TEXT")
            )


# ---------------------------------------------------------------------------
# DB initialisation
# ---------------------------------------------------------------------------
async def init_db() -> None:
    """
    Create all tables that are registered on ``Base.metadata`` and safely apply
    additive column extensions for existing tables without touching existing rows.

    Call this once during application startup.  It is a no-op if the
    tables and columns already exist.
    """
    # Import here to ensure all models are registered before we call
    # create_all.  The models __init__ does the heavy lifting.
    from app.database.base import Base  # noqa: F401
    import app.models  # noqa: F401 – registers every model on Base.metadata

    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.run_sync(_ensure_sms_columns_sync)

    log.info("Database tables and schema extensions verified.")


# ---------------------------------------------------------------------------
# Initial Admin Account Bootstrap
# ---------------------------------------------------------------------------
async def bootstrap_admin(db: AsyncSession | None = None) -> None:
    """
    Idempotently provision the initial administrator account on startup.
    Runs only if the administrator account does not already exist.
    Never overwrites an existing administrator's password automatically on restart.
    Safe against concurrent startup via try/except IntegrityError.
    """
    if not settings.ADMIN_USERNAME or not settings.ADMIN_PASSWORD:
        log.info("ADMIN_USERNAME or ADMIN_PASSWORD not configured. Skipping admin bootstrap.")
        return

    from sqlalchemy import select
    from sqlalchemy.exc import IntegrityError
    from app.core.security import hash_password
    from app.models.doctor import DoctorUser

    async def _execute_bootstrap(session: AsyncSession) -> None:
        try:
            result = await session.execute(
                select(DoctorUser).where(DoctorUser.username == settings.ADMIN_USERNAME)
            )
            existing = result.scalar_one_or_none()
            if existing is not None:
                log.info(
                    "Administrator account '%s' already exists. Skipping bootstrap.",
                    settings.ADMIN_USERNAME,
                )
                return

            admin = DoctorUser(
                username=settings.ADMIN_USERNAME,
                hashed_password=hash_password(settings.ADMIN_PASSWORD),
                full_name="System Administrator",
                email=f"{settings.ADMIN_USERNAME}@health-monitor.local",
                is_active=True,
                is_admin=True,
            )
            session.add(admin)
            await session.commit()
            log.info(
                "Initial administrator account '%s' created successfully.",
                settings.ADMIN_USERNAME,
            )
        except IntegrityError:
            await session.rollback()
            log.info(
                "Administrator account '%s' was already created concurrently.",
                settings.ADMIN_USERNAME,
            )
        except Exception as exc:
            await session.rollback()
            log.error(
                "Failed to bootstrap administrator account: %s",
                type(exc).__name__,
            )

    if db is not None:
        await _execute_bootstrap(db)
    else:
        async with AsyncSessionLocal() as session:
            await _execute_bootstrap(session)

