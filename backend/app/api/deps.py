"""
app/api/deps.py
Centralised FastAPI dependency re-exports.

Import your dependencies from here rather than from the individual security /
database modules so that call sites remain stable if the implementation moves.
"""
from __future__ import annotations

# Re-export database dependency
from app.database.session import get_db as get_db  # noqa: F401

# Re-export doctor/JWT authentication dependencies
from app.security.auth import (  # noqa: F401
    AuthPrincipal,
    assert_patient_scope,
    get_current_active_doctor,
    get_current_active_patient,
    get_current_doctor,
    get_current_principal,
    require_admin,
)

# Re-export device API-key dependencies
from app.security.device_auth import (  # noqa: F401
    get_authenticated_device,
    get_device_from_api_key,
)

__all__ = [
    "get_db",
    "AuthPrincipal",
    "assert_patient_scope",
    "get_current_principal",
    "get_current_active_patient",
    "get_current_doctor",
    "get_current_active_doctor",
    "require_admin",
    "get_device_from_api_key",
    "get_authenticated_device",
]
