"""
tests/test_patient_portal.py
Tests for Patient Portal authentication, JWT role isolation, admin PIN management,
and consistent UTC ISO timestamp serialization.
"""
from datetime import datetime, timezone
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token, decode_access_token, hash_password
from app.models.device import Device
from app.models.patient import Patient
from app.security.device_auth import generate_device_api_key, hash_device_api_key


@pytest.mark.asyncio
async def test_patient_portal_pin_creation_and_login(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
):
    """Doctor sets a Portal PIN on create/patch and patient logs in case-insensitively."""
    create_resp = await client.post(
        "/api/v1/patients",
        json={
            "patient_id": "P100",
            "full_name": "Portal Patient One",
            "age": 41,
            "portal_pin": "1234",
        },
        headers=auth_headers,
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["has_portal_pin"] is True
    assert "portal_pin_hash" not in created
    assert "portal_pin" not in created

    # Wrong PIN fails with 401
    bad_login = await client.post(
        "/api/v1/auth/patient-login",
        json={"patient_id": "p100", "pin": "9999"},
    )
    assert bad_login.status_code == 401

    # Trimmed, case-insensitive patient_id login succeeds
    good_login = await client.post(
        "/api/v1/auth/patient-login",
        json={"patient_id": "  p100  ", "pin": "1234"},
    )
    assert good_login.status_code == 200
    tok_data = good_login.json()
    assert tok_data["role"] == "patient"
    assert tok_data["patient_id"] == "P100"
    claims = decode_access_token(tok_data["access_token"])
    assert claims is not None
    assert claims["role"] == "patient"
    assert claims["patient_id"] == "P100"

    # /auth/patient-me returns patient profile
    me_resp = await client.get(
        "/api/v1/auth/patient-me",
        headers={"Authorization": f"Bearer {tok_data['access_token']}"},
    )
    assert me_resp.status_code == 200
    assert me_resp.json()["patient_id"] == "P100"

    # Admin updates/resets Portal PIN; old PIN rejected, new PIN works
    patch_resp = await client.patch(
        "/api/v1/patients/P100",
        json={"portal_pin": "56789"},
        headers=auth_headers,
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["has_portal_pin"] is True

    old_pin_retry = await client.post(
        "/api/v1/auth/patient-login",
        json={"patient_id": "P100", "pin": "1234"},
    )
    assert old_pin_retry.status_code == 401

    new_pin_login = await client.post(
        "/api/v1/auth/patient-login",
        json={"patient_id": "P100", "pin": "56789"},
    )
    assert new_pin_login.status_code == 200


@pytest.mark.asyncio
async def test_patient_login_rejects_missing_pin_and_archived(
    client: AsyncClient,
    db_session: AsyncSession,
):
    """Patients without a configured PIN get 401; archived patients get 403."""
    p_nopin = Patient(patient_id="P_NOPIN", full_name="No Pin Patient")
    p_arch = Patient(
        patient_id="P_ARCH",
        full_name="Archived Patient",
        portal_pin_hash=hash_password("4321"),
        is_archived=True,
    )
    db_session.add_all([p_nopin, p_arch])
    await db_session.commit()

    r1 = await client.post(
        "/api/v1/auth/patient-login",
        json={"patient_id": "P_NOPIN", "pin": "4321"},
    )
    assert r1.status_code == 401

    r2 = await client.post(
        "/api/v1/auth/patient-login",
        json={"patient_id": "P_ARCH", "pin": "4321"},
    )
    assert r2.status_code == 403


@pytest.mark.asyncio
async def test_patient_role_isolation_and_utc_timestamps(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
):
    """
    Patient JWT can read ONLY their own profile, vitals, ECG sessions, prescriptions,
    and messages, and receives 403 on another patient's data and all admin routes.
    """
    p1 = Patient(
        patient_id="P001",
        full_name="Patient One",
        phone_number="+8801711111111",
        portal_pin_hash=hash_password("1111"),
    )
    p2 = Patient(
        patient_id="P002",
        full_name="Patient Two",
        phone_number="+8801722222222",
        portal_pin_hash=hash_password("2222"),
    )
    db_session.add_all([p1, p2])
    await db_session.commit()
    await db_session.refresh(p1)
    await db_session.refresh(p2)

    full_k1, key_id1, prefix1, sec1 = generate_device_api_key()
    full_k2, key_id2, prefix2, sec2 = generate_device_api_key()
    d1 = Device(
        device_id="ESP32-P1",
        patient_id=p1.id,
        api_key_id=key_id1,
        api_key_prefix=prefix1,
        api_key_hash=hash_device_api_key(sec1),
        is_active=True,
    )
    d2 = Device(
        device_id="ESP32-P2",
        patient_id=p2.id,
        api_key_id=key_id2,
        api_key_prefix=prefix2,
        api_key_hash=hash_device_api_key(sec2),
        is_active=True,
    )
    db_session.add_all([d1, d2])
    await db_session.commit()

    # Ingest telemetry for P001 (using 1970 unsynced epoch) and P002
    r_ing1 = await client.post(
        "/api/v1/ingest",
        json={
            "device_id": "ESP32-P1",
            "patient_id": "P001",
            "session_id": "SES-P1-001",
            "batch_id": "SES-P1-001-B1",
            "sequence_number": 1,
            "recorded_at": "1970-01-01T00:00:10Z",
            "ecg_sampling_rate_hz": 250,
            "ecg_unit": "adc_counts",
            "ecg_samples": [512] * 50,
            "heart_rate_bpm": 76.0,
            "spo2_percent": 98.0,
            "temperature_c": 36.8,
            "lead_off": False,
            "is_simulated": False,
        },
        headers={"X-Device-API-Key": full_k1},
    )
    assert r_ing1.status_code == 200

    r_ing2 = await client.post(
        "/api/v1/ingest",
        json={
            "device_id": "ESP32-P2",
            "patient_id": "P002",
            "session_id": "SES-P2-001",
            "batch_id": "SES-P2-001-B1",
            "sequence_number": 1,
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "ecg_sampling_rate_hz": 250,
            "ecg_unit": "adc_counts",
            "ecg_samples": [520] * 50,
            "heart_rate_bpm": 82.0,
            "spo2_percent": 97.0,
            "temperature_c": 37.1,
            "lead_off": False,
            "is_simulated": False,
        },
        headers={"X-Device-API-Key": full_k2},
    )
    assert r_ing2.status_code == 200

    # Doctor issues a prescription and SMS for P001
    rx_resp = await client.post(
        "/api/v1/patients/P001/prescriptions",
        json={
            "assessment": "Mild fever",
            "medication": "Paracetamol",
            "dosage": "500 mg",
            "frequency": "Twice daily",
            "duration": "3 days",
            "send_sms": False,
        },
        headers=auth_headers,
    )
    assert rx_resp.status_code == 201

    msg_resp = await client.post(
        "/api/v1/patients/P001/messages",
        json={"body": "Rest well and drink fluids."},
        headers=auth_headers,
    )
    assert msg_resp.status_code == 201

    # Authenticate as P001
    p1_login = await client.post(
        "/api/v1/auth/patient-login",
        json={"patient_id": "P001", "pin": "1111"},
    )
    assert p1_login.status_code == 200
    p1_headers = {"Authorization": f"Bearer {p1_login.json()['access_token']}"}

    # Allowed own routes + verify UTC Z timestamps
    own_profile = await client.get("/api/v1/patients/P001", headers=p1_headers)
    assert own_profile.status_code == 200
    assert own_profile.json()["latest_vital"]["temperature_c"] == 36.8
    assert own_profile.json()["created_at"].endswith("Z")

    own_vitals = await client.get("/api/v1/patients/P001/readings", headers=p1_headers)
    assert own_vitals.status_code == 200
    assert len(own_vitals.json()) == 1
    # Unsynced 1970 timestamp was normalized to >= 2020 UTC and serialized with Z
    assert own_vitals.json()[0]["recorded_at"].startswith("202")
    assert own_vitals.json()[0]["recorded_at"].endswith("Z")
    assert own_vitals.json()[0]["created_at"].endswith("Z")

    own_ecg_list = await client.get("/api/v1/patients/P001/ecg-recordings", headers=p1_headers)
    assert own_ecg_list.status_code == 200
    assert len(own_ecg_list.json()) == 1
    assert own_ecg_list.json()[0]["recorded_at"].startswith("202")
    assert own_ecg_list.json()[0]["recorded_at"].endswith("Z")

    own_ecg_samples = await client.get("/api/v1/ecg-recordings/SES-P1-001/samples", headers=p1_headers)
    assert own_ecg_samples.status_code == 200
    assert own_ecg_samples.json()["recorded_at"].endswith("Z")

    own_rx = await client.get("/api/v1/patients/P001/prescriptions", headers=p1_headers)
    assert own_rx.status_code == 200
    assert len(own_rx.json()) == 1
    assert own_rx.json()[0]["created_at"].endswith("Z")

    own_msgs = await client.get("/api/v1/patients/P001/messages", headers=p1_headers)
    assert own_msgs.status_code == 200
    assert own_msgs.json()["total"] == 1
    assert own_msgs.json()["items"][0]["created_at"].endswith("Z")

    # Forbidden cross-patient routes (403)
    for url in [
        "/api/v1/patients/P002",
        "/api/v1/patients/P002/readings",
        "/api/v1/patients/P002/ecg-recordings",
        "/api/v1/patients/P002/prescriptions",
        "/api/v1/patients/P002/messages",
        "/api/v1/ecg/sessions/SES-P2-001",
        "/api/v1/ecg-recordings/SES-P2-001/samples",
    ]:
        r_cross = await client.get(url, headers=p1_headers)
        assert r_cross.status_code == 403, f"Expected 403 on {url}, got {r_cross.status_code}"

    # Forbidden admin routes (403)
    for method, url, body in [
        ("GET", "/api/v1/auth/me", None),
        ("GET", "/api/v1/patients", None),
        ("POST", "/api/v1/patients", {"patient_id": "P999", "full_name": "Evil"}),
        ("PATCH", "/api/v1/patients/P001", {"full_name": "Hacked"}),
        ("GET", "/api/v1/patients/P001/notes", None),
        ("POST", "/api/v1/patients/P001/prescriptions", {"assessment": "x", "medication": "y", "dosage": "1", "frequency": "1", "duration": "1"}),
        ("POST", "/api/v1/patients/P001/messages", {"body": "hack"}),
        ("GET", "/api/v1/devices", None),
        ("GET", "/api/v1/dashboard/stats", None),
        ("GET", "/api/v1/settings", None),
        ("GET", "/api/v1/prescriptions", None),
        ("GET", "/api/v1/messages/conversations", None),
        ("GET", "/api/v1/messages/unread-count", None),
        ("GET", "/api/v1/ecg/sessions", None),
    ]:
        if method == "GET":
            r_adm = await client.get(url, headers=p1_headers)
        elif method == "POST":
            r_adm = await client.post(url, json=body, headers=p1_headers)
        else:
            r_adm = await client.patch(url, json=body, headers=p1_headers)
        assert r_adm.status_code == 403, f"Expected 403 on {method} {url}, got {r_adm.status_code}"

    # Admin routes also serialize explicit UTC "Z" timestamps (dashboard/audit, settings, notes, devices)
    note_create = await client.post(
        "/api/v1/patients/P001/notes",
        json={"content": "Timestamp verification note"},
        headers=auth_headers,
    )
    assert note_create.status_code == 201
    assert note_create.json()["created_at"].endswith("Z")
    assert note_create.json()["updated_at"].endswith("Z")

    notes_list = await client.get("/api/v1/patients/P001/notes", headers=auth_headers)
    assert notes_list.status_code == 200
    assert notes_list.json()[0]["created_at"].endswith("Z")
    assert notes_list.json()[0]["updated_at"].endswith("Z")

    dash_resp = await client.get("/api/v1/dashboard/stats", headers=auth_headers)
    assert dash_resp.status_code == 200
    assert len(dash_resp.json()["recent_events"]) >= 1
    for ev in dash_resp.json()["recent_events"]:
        assert ev["created_at"].endswith("Z")

    settings_resp = await client.get("/api/v1/settings", headers=auth_headers)
    assert settings_resp.status_code == 200
    assert settings_resp.json()["server_time"].endswith("Z")

    devices_resp = await client.get("/api/v1/devices", headers=auth_headers)
    assert devices_resp.status_code == 200
    assert len(devices_resp.json()) >= 1
    for dev in devices_resp.json():
        assert dev["created_at"].endswith("Z")
        if dev["last_seen"] is not None:
            assert dev["last_seen"].endswith("Z")
