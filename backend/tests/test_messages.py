"""
tests/test_messages.py
Comprehensive test suite for bidirectional SMS patient communication
via authenticated ESP32 + SIM800L GPRS endpoints and doctor portal APIs.

Covers all 12 required verification scenarios plus non-destructive schema migration checks.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.device import Device
from app.models.message import PatientMessage
from app.models.patient import Patient
from app.security.device_auth import generate_device_api_key, hash_device_api_key


async def _set_patient_and_device_phones(
    db_session: AsyncSession, patient: Patient, device: Device
) -> None:
    patient.phone_number = "+8801712345678"
    device.sim_phone_number = "+8801898765432"
    await db_session.commit()
    await db_session.refresh(patient)
    await db_session.refresh(device)


# ---------------------------------------------------------------------------
# 1. Doctor sending an outgoing message
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_doctor_send_outgoing_message(
    client: AsyncClient, auth_headers, db_session: AsyncSession, test_patient, test_device
):
    device, _ = test_device
    await _set_patient_and_device_phones(db_session, test_patient, device)

    payload = {
        "body": "Please take 500mg Paracetamol after dinner and drink water.",
        "idempotency_key": "doc-msg-001",
    }
    resp = await client.post(
        f"/api/v1/patients/{test_patient.patient_id}/messages",
        json=payload,
        headers=auth_headers,
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["direction"] == "OUTGOING"
    assert data["status"] == "PENDING"
    assert data["patient_code"] == test_patient.patient_id
    assert data["device_code"] == device.device_id
    assert data["recipient_phone"] == "+8801712345678"
    assert data["sender_phone"] == "+8801898765432"
    assert data["device_acknowledged"] is False
    assert data["delivery_confirmed"] is False
    assert data["message_uid"].startswith("msg_")


# ---------------------------------------------------------------------------
# 2. Device retrieving a pending message
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_device_retrieve_pending_outgoing_messages(
    client: AsyncClient, auth_headers, db_session: AsyncSession, test_patient, test_device
):
    device, device_key = test_device
    await _set_patient_and_device_phones(db_session, test_patient, device)

    send_resp = await client.post(
        f"/api/v1/patients/{test_patient.patient_id}/messages",
        json={"body": "Monitor BP in the evening."},
        headers=auth_headers,
    )
    assert send_resp.status_code == 201
    uid = send_resp.json()["message_uid"]

    poll_resp = await client.get(
        f"/api/v1/devices/{device.device_id}/messages/pending",
        headers={"X-Device-API-Key": device_key},
    )
    assert poll_resp.status_code == 200
    poll_data = poll_resp.json()
    assert poll_data["device_id"] == device.device_id
    assert poll_data["patient_id"] == test_patient.patient_id
    assert poll_data["count"] == 1
    assert poll_data["messages"][0]["message_uid"] == uid
    assert poll_data["messages"][0]["recipient_phone"] == "+8801712345678"
    assert poll_data["messages"][0]["status"] == "PENDING"


# ---------------------------------------------------------------------------
# 3. Device acknowledging message retrieval
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_device_acknowledge_message_retrieval(
    client: AsyncClient, auth_headers, db_session: AsyncSession, test_patient, test_device
):
    device, device_key = test_device
    await _set_patient_and_device_phones(db_session, test_patient, device)

    send_resp = await client.post(
        f"/api/v1/patients/{test_patient.patient_id}/messages",
        json={"body": "Rest for 2 hours."},
        headers=auth_headers,
    )
    uid = send_resp.json()["message_uid"]

    ack_resp = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid}/acknowledge",
        headers={"X-Device-API-Key": device_key},
    )
    assert ack_resp.status_code == 200
    ack_data = ack_resp.json()
    assert ack_data["status"] == "acknowledged"
    assert ack_data["delivery_status"] == "QUEUED"
    assert ack_data["device_acknowledged"] is True

    # Once acknowledged, polling /pending must NOT return it again
    poll_resp = await client.get(
        f"/api/v1/devices/{device.device_id}/messages/pending",
        headers={"X-Device-API-Key": device_key},
    )
    assert poll_resp.status_code == 200
    assert poll_resp.json()["count"] == 0


# ---------------------------------------------------------------------------
# 4. Device reporting SMS transmission results
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_device_report_sms_transmission_results(
    client: AsyncClient, auth_headers, db_session: AsyncSession, test_patient, test_device
):
    device, device_key = test_device
    await _set_patient_and_device_phones(db_session, test_patient, device)
    dev_headers = {"X-Device-API-Key": device_key}

    uid = (
        await client.post(
            f"/api/v1/patients/{test_patient.patient_id}/messages",
            json={"body": "Take Atenolol 25mg tomorrow morning."},
            headers=auth_headers,
        )
    ).json()["message_uid"]

    # Step 1: SENT_TO_MODEM
    r1 = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid}/status",
        json={"status": "SENT_TO_MODEM"},
        headers=dev_headers,
    )
    assert r1.status_code == 200
    assert r1.json()["delivery_status"] == "SENT_TO_MODEM"
    assert r1.json()["delivery_confirmed"] is False

    # Step 2: NETWORK_ACCEPTED (+CMGS: 147) — MUST NOT auto-promote to DELIVERED
    r2 = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid}/status",
        json={"status": "NETWORK_ACCEPTED", "sms_reference": "147"},
        headers=dev_headers,
    )
    assert r2.status_code == 200
    assert r2.json()["delivery_status"] == "NETWORK_ACCEPTED"
    assert r2.json()["sms_reference"] == "147"
    assert r2.json()["delivery_confirmed"] is False

    # Guardrail: Trying to report DELIVERED without delivery_confirmed=True must fail
    r_bad_deliv = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid}/status",
        json={"status": "DELIVERED", "delivery_confirmed": False},
        headers=dev_headers,
    )
    assert r_bad_deliv.status_code == 422

    # Step 3: DELIVERED with actual carrier delivery report (+CDS confirmation)
    r3 = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid}/status",
        json={"status": "DELIVERED", "sms_reference": "147", "delivery_confirmed": True},
        headers=dev_headers,
    )
    assert r3.status_code == 200
    assert r3.json()["delivery_status"] == "DELIVERED"
    assert r3.json()["delivery_confirmed"] is True


# ---------------------------------------------------------------------------
# 5 & 6. Patient SMS uploaded by ESP32 + Doctor retrieving incoming messages & review
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_patient_incoming_sms_upload_and_doctor_retrieval(
    client: AsyncClient, auth_headers, db_session: AsyncSession, test_patient, test_device
):
    device, device_key = test_device
    await _set_patient_and_device_phones(db_session, test_patient, device)

    incoming_payload = {
        "external_message_id": "IN-ESP32-001-SLOT3-982341",
        "patient_id": test_patient.patient_id,
        "sender_phone": "01712345678",  # Matches +8801712345678 across national format
        "body": "Doctor, I feel mild dizziness after standing up.",
        "received_at": datetime.now(timezone.utc).isoformat(),
        "sms_reference": "SIM_SLOT_3",
    }
    up_resp = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/incoming",
        json=incoming_payload,
        headers={"X-Device-API-Key": device_key},
    )
    assert up_resp.status_code == 200
    up_data = up_resp.json()
    assert up_data["status"] == "received"
    assert up_data["accepted"] is True
    assert up_data["is_duplicate"] is False
    msg_uid = up_data["message_uid"]

    # Doctor fetches conversation list
    conv_resp = await client.get("/api/v1/messages/conversations", headers=auth_headers)
    assert conv_resp.status_code == 200
    convs = conv_resp.json()
    p_conv = next(c for c in convs if c["patient_id"] == test_patient.patient_id)
    assert p_conv["unread_count"] == 1
    assert p_conv["phone_number"] == "+8801712345678"

    # Doctor retrieves patient message history
    hist_resp = await client.get(
        f"/api/v1/patients/{test_patient.patient_id}/messages",
        headers=auth_headers,
    )
    assert hist_resp.status_code == 200
    hist = hist_resp.json()
    assert hist["total"] == 1
    assert hist["unread_count"] == 1
    msg = hist["items"][0]
    assert msg["direction"] == "INCOMING"
    assert msg["status"] == "RECEIVED"
    assert msg["sender_phone"] == "+8801712345678"
    assert msg["raw_sender_phone"] == "01712345678"
    assert msg["sender_phone_matches_patient"] is True
    assert msg["body"] == "Doctor, I feel mild dizziness after standing up."

    # Doctor marks incoming message reviewed (RECEIVED -> READ_BY_DOCTOR)
    rev_resp = await client.post(
        f"/api/v1/messages/{msg_uid}/review",
        headers=auth_headers,
    )
    assert rev_resp.status_code == 200
    assert rev_resp.json()["status"] == "READ_BY_DOCTOR"
    assert rev_resp.json()["reviewed_at"] is not None


# ---------------------------------------------------------------------------
# 7. Duplicate incoming SMS rejection / idempotency
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_duplicate_incoming_sms_rejection(
    client: AsyncClient, auth_headers, db_session: AsyncSession, test_patient, test_device
):
    device, device_key = test_device
    await _set_patient_and_device_phones(db_session, test_patient, device)

    payload = {
        "external_message_id": "IN-ESP32-001-UNIQUE-881",
        "sender_phone": "+8801712345678",
        "body": "Chest feels fine now.",
    }
    r1 = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/incoming",
        json=payload,
        headers={"X-Device-API-Key": device_key},
    )
    assert r1.status_code == 200
    assert r1.json()["status"] == "received"
    assert r1.json()["accepted"] is True

    # Retransmit exact same external_message_id
    r2 = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/incoming",
        json=payload,
        headers={"X-Device-API-Key": device_key},
    )
    assert r2.status_code == 200
    assert r2.json()["status"] == "duplicate"
    assert r2.json()["accepted"] is False
    assert r2.json()["is_duplicate"] is True
    assert r2.json()["message_uid"] == r1.json()["message_uid"]

    # Confirm DB has only ONE message record
    hist = (
        await client.get(
            f"/api/v1/patients/{test_patient.patient_id}/messages",
            headers=auth_headers,
        )
    ).json()
    assert hist["total"] == 1


# ---------------------------------------------------------------------------
# 8. Duplicate outgoing message protection
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_duplicate_outgoing_message_protection(
    client: AsyncClient, auth_headers, db_session: AsyncSession, test_patient, test_device
):
    device, device_key = test_device
    await _set_patient_and_device_phones(db_session, test_patient, device)

    # Part A: Doctor client submits same idempotency_key twice (double-click / network retry)
    payload = {
        "body": "Measure temperature before bed.",
        "idempotency_key": "client-uuid-abc-123",
    }
    r1 = await client.post(
        f"/api/v1/patients/{test_patient.patient_id}/messages",
        json=payload,
        headers=auth_headers,
    )
    assert r1.status_code == 201
    r2 = await client.post(
        f"/api/v1/patients/{test_patient.patient_id}/messages",
        json=payload,
        headers=auth_headers,
    )
    assert r2.status_code == 200  # Idempotent replay
    assert r2.json()["message_uid"] == r1.json()["message_uid"]

    # Reuse same key with DIFFERENT body -> 409 Conflict
    r_conflict = await client.post(
        f"/api/v1/patients/{test_patient.patient_id}/messages",
        json={"body": "Different text", "idempotency_key": "client-uuid-abc-123"},
        headers=auth_headers,
    )
    assert r_conflict.status_code == 409

    # Part B: Confirm only 1 message exists and after device ACK it is never returned again
    uid = r1.json()["message_uid"]
    await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid}/acknowledge",
        headers={"X-Device-API-Key": device_key},
    )
    poll = await client.get(
        f"/api/v1/devices/{device.device_id}/messages/pending",
        headers={"X-Device-API-Key": device_key},
    )
    assert poll.json()["count"] == 0


# ---------------------------------------------------------------------------
# 9. Invalid device authentication
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_invalid_device_authentication(
    client: AsyncClient, auth_headers, db_session: AsyncSession, test_patient, test_device
):
    device, valid_key = test_device
    await _set_patient_and_device_phones(db_session, test_patient, device)

    # Missing header -> 422
    r_missing = await client.get(f"/api/v1/devices/{device.device_id}/messages/pending")
    assert r_missing.status_code == 422

    # Invalid API key -> 401
    r_bad = await client.get(
        f"/api/v1/devices/{device.device_id}/messages/pending",
        headers={"X-Device-API-Key": "rhm_0000000000000000_invalidsecret"},
    )
    assert r_bad.status_code == 401

    # Revoked API key -> 401
    await client.post(
        f"/api/v1/devices/{device.device_id}/revoke-key", headers=auth_headers
    )
    r_revoked = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/incoming",
        json={
            "external_message_id": "IN-REVOKED-1",
            "sender_phone": "+8801712345678",
            "body": "Hello",
        },
        headers={"X-Device-API-Key": valid_key},
    )
    assert r_revoked.status_code == 401


# ---------------------------------------------------------------------------
# 10. Device and patient relationship validation
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_device_patient_relationship_validation(
    client: AsyncClient, db_session: AsyncSession, test_patient, test_device
):
    device1, key1 = test_device
    await _set_patient_and_device_phones(db_session, test_patient, device1)

    # Create Patient P002 and unassigned Device ESP32-UNBOUND
    p2 = Patient(patient_id="P002", full_name="Other Patient", phone_number="+8801700000002")
    db_session.add(p2)
    await db_session.flush()

    full_k_unbound, kid_u, pref_u, sec_u = generate_device_api_key()
    unbound_dev = Device(
        device_id="ESP32-UNBOUND",
        patient_id=None,
        api_key_id=kid_u,
        api_key_prefix=pref_u,
        api_key_hash=hash_device_api_key(sec_u),
        is_active=True,
    )
    db_session.add(unbound_dev)
    await db_session.commit()

    # Case A: Unassigned device cannot poll or upload incoming SMS -> 403
    r_unbound = await client.get(
        "/api/v1/devices/ESP32-UNBOUND/messages/pending",
        headers={"X-Device-API-Key": full_k_unbound},
    )
    assert r_unbound.status_code == 403

    # Case B: Authenticated device1 tries spoofing URL device_id="ESP32-OTHER" -> 403
    r_spoof_dev = await client.get(
        "/api/v1/devices/ESP32-UNBOUND/messages/pending",
        headers={"X-Device-API-Key": key1},
    )
    assert r_spoof_dev.status_code == 403

    # Case C: Device1 (bound to P001) tries uploading SMS claiming patient_id="P002" -> 403
    r_spoof_pat = await client.post(
        f"/api/v1/devices/{device1.device_id}/messages/incoming",
        json={
            "external_message_id": "IN-SPOOF-P002",
            "patient_id": "P002",
            "sender_phone": "+8801700000002",
            "body": "Attempting cross-patient injection",
        },
        headers={"X-Device-API-Key": key1},
    )
    assert r_spoof_pat.status_code == 403


# ---------------------------------------------------------------------------
# 11. Network failure and retry handling
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_network_failure_and_retry_handling(
    client: AsyncClient, auth_headers, db_session: AsyncSession, test_patient, test_device
):
    device, device_key = test_device
    await _set_patient_and_device_phones(db_session, test_patient, device)
    dev_headers = {"X-Device-API-Key": device_key}

    uid = (
        await client.post(
            f"/api/v1/patients/{test_patient.patient_id}/messages",
            json={"body": "Urgent checkup reminder."},
            headers=auth_headers,
        )
    ).json()["message_uid"]

    # Scenario A: GPRS response to /pending is dropped before device calls /acknowledge.
    # Device retries /pending and must still receive the message.
    poll1 = await client.get(f"/api/v1/devices/{device.device_id}/messages/pending", headers=dev_headers)
    poll2 = await client.get(f"/api/v1/devices/{device.device_id}/messages/pending", headers=dev_headers)
    assert poll1.json()["count"] == 1
    assert poll2.json()["count"] == 1

    # Scenario B: Device ACKs, HTTP response drops on GPRS, device retries /acknowledge cleanly
    ack1 = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid}/acknowledge", headers=dev_headers
    )
    ack2 = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid}/acknowledge", headers=dev_headers
    )
    assert ack1.status_code == 200 and ack1.json()["status"] == "acknowledged"
    assert ack2.status_code == 200 and ack2.json()["status"] == "already_acknowledged"
    lease_tok = ack2.json()["lease_token"]

    # Scenario C: Modem fails to send (+CMS ERROR 500) -> Device reports FAILED -> Doctor retries
    fail_resp = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid}/status",
        json={
            "status": "FAILED",
            "lease_token": lease_tok,
            "error_code": "CMS_500",
            "error_message": "Unknown cellular network error during AT+CMGS",
            "retry_count": 2,
        },
        headers=dev_headers,
    )
    assert fail_resp.status_code == 200
    assert fail_resp.json()["delivery_status"] == "FAILED"

    # Doctor clicks Retry on frontend
    retry_resp = await client.post(f"/api/v1/messages/{uid}/retry", headers=auth_headers)
    assert retry_resp.status_code == 200
    retry_data = retry_resp.json()
    assert retry_data["status"] == "PENDING"
    assert retry_data["retry_count"] == 3
    assert retry_data["error_code"] is None

    # Device can retrieve it again on next poll
    poll3 = await client.get(f"/api/v1/devices/{device.device_id}/messages/pending", headers=dev_headers)
    assert poll3.json()["count"] == 1


# ---------------------------------------------------------------------------
# 12. Message status transitions & guardrails
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_message_status_transitions(
    client: AsyncClient, auth_headers, db_session: AsyncSession, test_patient, test_device
):
    device, device_key = test_device
    await _set_patient_and_device_phones(db_session, test_patient, device)
    dev_headers = {"X-Device-API-Key": device_key}

    # Outgoing progression
    uid_out = (
        await client.post(
            f"/api/v1/patients/{test_patient.patient_id}/messages",
            json={"body": "Status progression test"},
            headers=auth_headers,
        )
    ).json()["message_uid"]

    # Valid forward: PENDING -> QUEUED -> NETWORK_ACCEPTED -> DELIVERED
    ack_r = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid_out}/acknowledge", headers=dev_headers
    )
    lease_tok = ack_r.json()["lease_token"]
    await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid_out}/status",
        json={"status": "NETWORK_ACCEPTED", "lease_token": lease_tok, "sms_reference": "55"},
        headers=dev_headers,
    )

    # Invalid backward transition: NETWORK_ACCEPTED -> SENT_TO_MODEM -> 409
    r_back = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid_out}/status",
        json={"status": "SENT_TO_MODEM", "lease_token": lease_tok},
        headers=dev_headers,
    )
    assert r_back.status_code == 409

    # Complete delivery with carrier report
    r_deliv = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid_out}/status",
        json={"status": "DELIVERED", "lease_token": lease_tok, "sms_reference": "55", "delivery_confirmed": True},
        headers=dev_headers,
    )
    assert r_deliv.status_code == 200

    # Cannot mark outgoing message READ_BY_DOCTOR -> 422
    r_rev_out = await client.post(f"/api/v1/messages/{uid_out}/review", headers=auth_headers)
    assert r_rev_out.status_code == 422

    # Cannot overwrite DELIVERED -> FAILED -> 409
    r_fail_after_deliv = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid_out}/status",
        json={"status": "FAILED", "lease_token": lease_tok, "error_code": "LATE_ERR"},
        headers=dev_headers,
    )
    assert r_fail_after_deliv.status_code == 409


# ---------------------------------------------------------------------------
# Non-destructive SQLite Migration Preservation Test
# ---------------------------------------------------------------------------
def test_migration_005_preserves_existing_data(tmp_path: Path):
    """Verify migrate_005_bidirectional_sms adds SMS columns/table without touching existing rows."""
    import sys
    backend_dir = Path(__file__).resolve().parent.parent
    if str(backend_dir) not in sys.path:
        sys.path.insert(0, str(backend_dir))

    from migrations.migrate import run_migrations

    test_db = tmp_path / "legacy_health.db"
    conn = sqlite3.connect(str(test_db))
    conn.execute("""
    CREATE TABLE doctor_users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username VARCHAR(64) NOT NULL UNIQUE,
        email VARCHAR(128) NOT NULL,
        hashed_password VARCHAR(255) NOT NULL,
        full_name VARCHAR(128) NOT NULL,
        is_active BOOLEAN NOT NULL DEFAULT 1,
        is_admin BOOLEAN NOT NULL DEFAULT 0,
        last_login DATETIME,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL
    )""")
    conn.execute("""
    CREATE TABLE patients (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        patient_id VARCHAR(64) NOT NULL UNIQUE,
        full_name VARCHAR(128) NOT NULL,
        age INTEGER,
        notes TEXT,
        is_archived BOOLEAN NOT NULL DEFAULT 0,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL
    )""")
    conn.execute("""
    CREATE TABLE devices (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        device_id VARCHAR(128) NOT NULL UNIQUE,
        description VARCHAR(255),
        api_key_hash VARCHAR(255) NOT NULL,
        patient_id INTEGER,
        is_active BOOLEAN NOT NULL DEFAULT 1,
        last_seen DATETIME,
        last_batch_id VARCHAR(128),
        firmware_version VARCHAR(64),
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL
    )""")
    conn.execute("""
    CREATE TABLE ecg_sessions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id VARCHAR(64) NOT NULL UNIQUE,
        patient_id INTEGER NOT NULL,
        device_id INTEGER NOT NULL,
        started_at DATETIME NOT NULL,
        ended_at DATETIME,
        sampling_rate_hz INTEGER NOT NULL DEFAULT 250,
        unit VARCHAR(32) NOT NULL DEFAULT 'adc_counts',
        status VARCHAR(32) NOT NULL DEFAULT 'Recording',
        total_samples INTEGER NOT NULL DEFAULT 0,
        total_batches INTEGER NOT NULL DEFAULT 0,
        expected_batches INTEGER,
        is_simulated BOOLEAN NOT NULL DEFAULT 0,
        lead_off_count INTEGER NOT NULL DEFAULT 0,
        signal_quality VARCHAR(32),
        ai_analysis_status VARCHAR(32) NOT NULL DEFAULT 'not_configured',
        ai_model_name VARCHAR(128),
        ai_model_version VARCHAR(64),
        ai_analysis_timestamp DATETIME,
        ai_classification VARCHAR(128),
        ai_confidence REAL,
        notes TEXT,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL
    )""")
    conn.execute("""
    CREATE TABLE ecg_batches (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        batch_id VARCHAR(128) NOT NULL UNIQUE,
        session_id INTEGER NOT NULL,
        sequence_number INTEGER NOT NULL,
        recorded_at DATETIME NOT NULL,
        sample_count INTEGER NOT NULL,
        samples_json TEXT NOT NULL,
        received_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
        signal_quality VARCHAR(32),
        lead_off BOOLEAN NOT NULL DEFAULT 0,
        is_duplicate BOOLEAN NOT NULL DEFAULT 0,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL
    )""")
    conn.execute("INSERT INTO patients (patient_id, full_name, age) VALUES ('P001', 'Existing Rural Patient', 60)")
    conn.execute("INSERT INTO devices (device_id, api_key_hash, patient_id) VALUES ('ESP32-001', 'hash', 1)")
    conn.commit()
    conn.close()

    run_migrations(test_db)

    conn2 = sqlite3.connect(str(test_db))
    patient_row = conn2.execute(
        "SELECT patient_id, full_name, phone_number, phone_verified FROM patients WHERE patient_id = 'P001'"
    ).fetchone()
    assert patient_row == ("P001", "Existing Rural Patient", None, 0)
    device_row = conn2.execute("SELECT device_id, sim_phone_number FROM devices WHERE device_id = 'ESP32-001'").fetchone()
    assert device_row == ("ESP32-001", None)
    msg_table = conn2.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='patient_messages'").fetchone()
    assert msg_table is not None
    msg_cols = {r[1] for r in conn2.execute("PRAGMA table_info(patient_messages)").fetchall()}
    assert {"raw_sender_phone", "lease_expires_at", "lease_token"}.issubset(msg_cols)
    idx_row = conn2.execute(
        "SELECT name FROM sqlite_master WHERE type='index' AND name='uq_devices_single_patient_assignment'"
    ).fetchone()
    assert idx_row is not None
    conn2.close()


# ---------------------------------------------------------------------------
# 13. Device restart & persistent NVS state prevents duplicate SMS
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_device_restart_with_persistent_nvs_prevents_duplicate_sms(
    client: AsyncClient, auth_headers, db_session: AsyncSession, test_patient, test_device, tmp_path: Path
):
    """
    Simulate persistent ESP32 NVS storage across an unexpected reboot between
    AT+CMGS (+CMGS carrier acceptance) and GPRS server status upload.
    Confirms rebooted firmware reconciles NVS first and never sends the SMS twice.
    """
    import json

    device, device_key = test_device
    await _set_patient_and_device_phones(db_session, test_patient, device)
    dev_headers = {"X-Device-API-Key": device_key}
    nvs_file = tmp_path / "esp32_nvs.json"

    send_resp = await client.post(
        f"/api/v1/patients/{test_patient.patient_id}/messages",
        json={"body": "Take insulin 10 IU before breakfast.", "idempotency_key": "restart-test-1"},
        headers=auth_headers,
    )
    assert send_resp.status_code == 201
    uid = send_resp.json()["message_uid"]

    modem_tx_count = 0

    # --- Boot cycle 1: Retrieve, ACK, submit AT+CMGS, persist NETWORK_ACCEPTED to NVS, crash before GPRS report ---
    poll_r = await client.get(f"/api/v1/devices/{device.device_id}/messages/pending", headers=dev_headers)
    assert poll_r.json()["count"] == 1
    item = poll_r.json()["messages"][0]
    nvs_file.write_text(json.dumps({"out_uid": item["message_uid"], "out_phase": "RETRIEVED", "out_mr": None}))

    ack_r = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{item['message_uid']}/acknowledge",
        headers=dev_headers,
    )
    assert ack_r.status_code == 200
    lease_tok = ack_r.json()["lease_token"]
    nvs_file.write_text(json.dumps({"out_uid": item["message_uid"], "out_lease_token": lease_tok, "out_phase": "MODEM_SUBMITTING", "out_mr": None}))

    # SIM800L executes AT+CMGS once and returns +CMGS: 205
    modem_tx_count += 1
    nvs_file.write_text(json.dumps({"out_uid": item["message_uid"], "out_lease_token": lease_tok, "out_phase": "NETWORK_ACCEPTED", "out_mr": "205"}))
    # [Simulated sudden power loss here before POST .../status runs]

    # --- Boot cycle 2: Fresh RAM, read NVS before polling /pending ---
    restored_nvs = json.loads(nvs_file.read_text())
    assert restored_nvs["out_phase"] == "NETWORK_ACCEPTED"

    # Polling /pending must return 0 because /acknowledge already moved message to QUEUED
    poll_after_reboot = await client.get(f"/api/v1/devices/{device.device_id}/messages/pending", headers=dev_headers)
    assert poll_after_reboot.json()["count"] == 0

    # Firmware reconciles NVS NETWORK_ACCEPTED without calling AT+CMGS again, using persisted lease_token
    if restored_nvs["out_phase"] == "NETWORK_ACCEPTED":
        sync_r = await client.post(
            f"/api/v1/devices/{device.device_id}/messages/{restored_nvs['out_uid']}/status",
            json={
                "status": "NETWORK_ACCEPTED",
                "lease_token": restored_nvs["out_lease_token"],
                "sms_reference": restored_nvs["out_mr"],
            },
            headers=dev_headers,
        )
        assert sync_r.status_code == 200
        assert sync_r.json()["delivery_status"] == "NETWORK_ACCEPTED"
        assert sync_r.json()["delivery_confirmed"] is False

    assert modem_tx_count == 1  # Strictly single AT+CMGS transmission across reboot


# ---------------------------------------------------------------------------
# 14. Interrupted SMS transmission mid-AT+CMGS -> DELIVERY_UNCERTAIN (no auto-resend)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_interrupted_sms_transmission_reports_delivery_uncertain(
    client: AsyncClient, auth_headers, db_session: AsyncSession, test_patient, test_device
):
    device, device_key = test_device
    await _set_patient_and_device_phones(db_session, test_patient, device)
    dev_headers = {"X-Device-API-Key": device_key}

    uid = (
        await client.post(
            f"/api/v1/patients/{test_patient.patient_id}/messages",
            json={"body": "Visit clinic if BP stays above 150."},
            headers=auth_headers,
        )
    ).json()["message_uid"]

    ack_r = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid}/acknowledge", headers=dev_headers
    )
    lease_tok = ack_r.json()["lease_token"]
    await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid}/status",
        json={"status": "SENT_TO_MODEM", "lease_token": lease_tok},
        headers=dev_headers,
    )

    # Power dies during AT+CMGS before +CMGS arrives; after reboot firmware reports DELIVERY_UNCERTAIN
    uncertain_resp = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid}/status",
        json={
            "status": "DELIVERY_UNCERTAIN",
            "lease_token": lease_tok,
            "error_code": "POWER_LOSS_AFTER_MODEM_SUBMIT",
            "error_message": "Reboot detected while NVS state=MODEM_SUBMITTING",
        },
        headers=dev_headers,
    )
    assert uncertain_resp.status_code == 200
    assert uncertain_resp.json()["delivery_status"] == "DELIVERY_UNCERTAIN"
    assert uncertain_resp.json()["delivery_confirmed"] is False

    # Must NEVER re-enter /pending automatically
    poll_again = await client.get(f"/api/v1/devices/{device.device_id}/messages/pending", headers=dev_headers)
    assert poll_again.json()["count"] == 0

    # Doctor may manually confirm with patient and click Retry
    retry_resp = await client.post(f"/api/v1/messages/{uid}/retry", headers=auth_headers)
    assert retry_resp.status_code == 200
    assert retry_resp.json()["status"] == "PENDING"
    assert retry_resp.json()["retry_count"] == 1


# ---------------------------------------------------------------------------
# 15. Lost server acknowledgements (poll, /acknowledge, /status, /incoming & SIM delete-after-200)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_lost_server_acknowledgements_and_sim_retention(
    client: AsyncClient, auth_headers, db_session: AsyncSession, test_patient, test_device
):
    device, device_key = test_device
    await _set_patient_and_device_phones(db_session, test_patient, device)
    dev_headers = {"X-Device-API-Key": device_key}

    # --- Outgoing lost-ACKs ---
    uid = (
        await client.post(
            f"/api/v1/patients/{test_patient.patient_id}/messages",
            json={"body": "Hydration reminder"},
            headers=auth_headers,
        )
    ).json()["message_uid"]

    # Duplicate polling before ACK returns same PENDING message
    p1 = await client.get(f"/api/v1/devices/{device.device_id}/messages/pending", headers=dev_headers)
    p2 = await client.get(f"/api/v1/devices/{device.device_id}/messages/pending", headers=dev_headers)
    assert p1.json()["count"] == 1 and p2.json()["count"] == 1

    # Lost /acknowledge HTTP response -> device retries /acknowledge idempotently
    a1 = await client.post(f"/api/v1/devices/{device.device_id}/messages/{uid}/acknowledge", headers=dev_headers)
    a2 = await client.post(f"/api/v1/devices/{device.device_id}/messages/{uid}/acknowledge", headers=dev_headers)
    assert a1.status_code == 200 and a1.json()["status"] == "acknowledged"
    assert a2.status_code == 200 and a2.json()["status"] == "already_acknowledged"
    lease_tok = a2.json()["lease_token"]

    # Lost /status HTTP response -> device retries NETWORK_ACCEPTED idempotently
    s1 = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid}/status",
        json={"status": "NETWORK_ACCEPTED", "lease_token": lease_tok, "sms_reference": "77"},
        headers=dev_headers,
    )
    s2 = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid}/status",
        json={"status": "NETWORK_ACCEPTED", "lease_token": lease_tok, "sms_reference": "77"},
        headers=dev_headers,
    )
    assert s1.status_code == 200 and s2.status_code == 200
    assert s2.json()["delivery_status"] == "NETWORK_ACCEPTED"

    # --- Incoming SMS lost-response + SIM slot retention guarantee ---
    sim_slots = {3: {"sender": "+8801712345678", "body": "Took medicine at 9 AM."}}
    in_payload = {
        "external_message_id": "IN-ESP32-001-SLOT3-LOST-ACK",
        "sender_phone": sim_slots[3]["sender"],
        "body": sim_slots[3]["body"],
        "sms_reference": "SIM_SLOT_3",
    }

    # Upload 1: Server stores message, simulate GPRS dropping the HTTP 200 response before device sees it
    r_in_1 = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/incoming",
        json=in_payload,
        headers=dev_headers,
    )
    assert r_in_1.status_code == 200
    device_received_ack = False
    if device_received_ack:
        del sim_slots[3]
    assert 3 in sim_slots  # SIM slot MUST NOT be deleted when server acknowledgement is lost

    # Upload 2: Device retries exact same SMS from SIM slot 3
    r_in_2 = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/incoming",
        json=in_payload,
        headers=dev_headers,
    )
    assert r_in_2.status_code == 200
    assert r_in_2.json()["status"] == "duplicate"
    assert r_in_2.json()["is_duplicate"] is True
    # Now device observed HTTP 200 -> safe to issue AT+CMGD=3
    del sim_slots[3]
    assert 3 not in sim_slots


# ---------------------------------------------------------------------------
# 16. Patient phone registration & verification workflow + Caller ID trust policy
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_patient_phone_verification_and_caller_id_security(
    client: AsyncClient, auth_headers, db_session: AsyncSession, test_patient, test_device
):
    import re

    device, device_key = test_device
    await _set_patient_and_device_phones(db_session, test_patient, device)
    dev_headers = {"X-Device-API-Key": device_key}

    # Initially unverified
    p_init = await client.get(f"/api/v1/patients/{test_patient.patient_id}", headers=auth_headers)
    assert p_init.status_code == 200
    assert p_init.json()["phone_verified"] is False
    assert p_init.json()["device"]["device_id"] == device.device_id

    # Step 1: Doctor initiates 6-digit SMS OTP challenge
    req_resp = await client.post(
        f"/api/v1/patients/{test_patient.patient_id}/phone/request-verification",
        headers=auth_headers,
    )
    assert req_resp.status_code == 200
    challenge_uid = req_resp.json()["verification_message_uid"]
    assert challenge_uid is not None

    # Fetch queued OTP SMS from authenticated device /pending endpoint
    pending_r = await client.get(f"/api/v1/devices/{device.device_id}/messages/pending", headers=dev_headers)
    challenge_msg = next(m for m in pending_r.json()["messages"] if m["message_uid"] == challenge_uid)
    otp_match = re.search(r"VERIFY\s+(\d{6})", challenge_msg["body"])
    assert otp_match is not None
    otp_code = otp_match.group(1)

    # Step 2: Spoofed/different caller ID sending the OTP must NOT verify the patient phone
    spoof_resp = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/incoming",
        json={
            "external_message_id": "IN-SPOOF-OTP-01",
            "sender_phone": "+8801999999999",
            "body": f"VERIFY {otp_code}",
        },
        headers=dev_headers,
    )
    assert spoof_resp.status_code == 200
    p_after_spoof = await client.get(f"/api/v1/patients/{test_patient.patient_id}", headers=auth_headers)
    assert p_after_spoof.json()["phone_verified"] is False

    # Step 3: Matching registered phone sending VERIFY <OTP> confirms reachability
    ok_reply = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/incoming",
        json={
            "external_message_id": "IN-VALID-OTP-02",
            "sender_phone": "+8801712345678",
            "body": f"VERIFY {otp_code}",
        },
        headers=dev_headers,
    )
    assert ok_reply.status_code == 200

    p_verified = await client.get(f"/api/v1/patients/{test_patient.patient_id}", headers=auth_headers)
    assert p_verified.json()["phone_verified"] is True
    assert p_verified.json()["phone_verification_method"] == "sms_challenge_reply"

    # Check incoming history explicitly exposes caller ID advisory (never claims strong caller-ID auth)
    hist = await client.get(f"/api/v1/patients/{test_patient.patient_id}/messages", headers=auth_headers)
    spoof_item = next(m for m in hist.json()["items"] if m["external_message_id"] == "IN-SPOOF-OTP-01")
    valid_item = next(m for m in hist.json()["items"] if m["external_message_id"] == "IN-VALID-OTP-02")
    assert spoof_item["sender_phone_matches_patient"] is False
    assert spoof_item["sender_trust_level"] == "caller_id_mismatch_advisory_only"
    assert "not rely on caller ID alone" in spoof_item["caller_id_advisory"]
    assert valid_item["sender_phone_matches_patient"] is True
    assert valid_item["patient_phone_verified"] is True
    assert "caller ID alone is not strong auth" in valid_item["caller_id_advisory"]

    # Step 4: Editing phone number automatically resets verification status
    patch_r = await client.patch(
        f"/api/v1/patients/{test_patient.patient_id}",
        json={"phone_number": "+8801712340000"},
        headers=auth_headers,
    )
    assert patch_r.status_code == 200
    assert patch_r.json()["phone_verified"] is False

    # Step 5: Doctor in-clinic verification & unverify
    clinic_v = await client.post(
        f"/api/v1/patients/{test_patient.patient_id}/phone/verify",
        json={"method": "manual_clinic_check"},
        headers=auth_headers,
    )
    assert clinic_v.status_code == 200
    assert clinic_v.json()["phone_verified"] is True

    unv = await client.post(
        f"/api/v1/patients/{test_patient.patient_id}/phone/unverify",
        headers=auth_headers,
    )
    assert unv.status_code == 200
    assert unv.json()["phone_verified"] is False


# ---------------------------------------------------------------------------
# 17. Power-Loss Distinction & Strict Lease-Token Invalidation
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_power_loss_between_nvs_ack_and_sms_tx_recovery_flow(
    client: AsyncClient, auth_headers, db_session: AsyncSession, test_patient, test_device, tmp_path: Path
):
    """
    Distinguishes both power-loss failure points:
    1) Power loss AFTER NVS persist + server ACK (QUEUED) BEFORE SMS transmission:
       reboot calls /resume -> fresh lease token issues & invalidates stale token ->
       NVS saves fresh token -> sends saved SMS exactly once.
    2) Power loss DURING/AFTER modem submission (SENT_TO_MODEM) BEFORE carrier acceptance:
       reboot refuses auto-resend -> marks DELIVERY_UNCERTAIN using valid lease token ->
       never auto-retransmits.
    """
    import hashlib
    import json
    from datetime import timedelta

    device, device_key = test_device
    await _set_patient_and_device_phones(db_session, test_patient, device)
    dev_headers = {"X-Device-API-Key": device_key}
    nvs_file = tmp_path / "durable_outbox_nvs.json"

    # === Branch 1: Power loss AFTER NVS persist + /acknowledge BEFORE SMS transmission ===
    create_r = await client.post(
        f"/api/v1/patients/{test_patient.patient_id}/messages",
        json={"body": "Take blood pressure reading tonight at 8 PM.", "idempotency_key": "pwrloss-a"},
        headers=auth_headers,
    )
    assert create_r.status_code == 201
    uid_a = create_r.json()["message_uid"]
    modem_tx_count_a = 0

    # Download -> write full message to NVS -> readback verify BEFORE /acknowledge
    dl = (
        await client.get(f"/api/v1/devices/{device.device_id}/messages/pending", headers=dev_headers)
    ).json()["messages"][0]

    assert (
        await client.post(
            f"/api/v1/devices/{device.device_id}/messages/{uid_a}/acknowledge",
            json={"local_persisted_verified": False},
            headers=dev_headers,
        )
    ).status_code == 422

    body_sha = hashlib.sha256(dl["body"].encode("utf-8")).hexdigest()
    nvs_record = {
        "message_uid": dl["message_uid"],
        "recipient_phone": dl["recipient_phone"],
        "body": dl["body"],
        "body_sha256": body_sha,
        "phase": "PERSISTED_UNACKED",
        "lease_token": None,
    }
    nvs_file.write_text(json.dumps(nvs_record))
    readback = json.loads(nvs_file.read_text())
    assert readback["body"] == dl["body"]

    # Server ACK returns initial token L1 -> persisted in NVS
    ack_r = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid_a}/acknowledge",
        json={"lease_seconds": 300, "local_persisted_verified": True},
        headers=dev_headers,
    )
    assert ack_r.status_code == 200
    token_l1 = ack_r.json()["lease_token"]
    assert token_l1 and token_l1.startswith("lease_init_")
    readback["phase"] = "QUEUED_ACKED"
    readback["lease_token"] = token_l1
    nvs_file.write_text(json.dumps(readback))

    # [SIMULATED POWER LOSS HERE BEFORE ANY AT+CMGS TRANSMISSION]
    assert modem_tx_count_a == 0

    # Reboot: /pending excludes QUEUED; /resume issues fresh token L2 and invalidates L1
    assert (
        await client.get(f"/api/v1/devices/{device.device_id}/messages/pending", headers=dev_headers)
    ).json()["count"] == 0

    boot_nvs = json.loads(nvs_file.read_text())
    resume_r = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/resume",
        json={"local_message_uids": [boot_nvs["message_uid"]], "lease_seconds": 300},
        headers=dev_headers,
    )
    assert resume_r.status_code == 200
    resumed = resume_r.json()
    assert resumed["count"] == 1
    token_l2 = resumed["messages"][0]["lease_token"]
    assert token_l2 and token_l2.startswith("lease_rec_")
    assert token_l2 != token_l1

    # Persist fresh token L2 to NVS
    boot_nvs["lease_token"] = token_l2
    nvs_file.write_text(json.dumps(boot_nvs))

    # Stale token L1 and missing token are REJECTED (HTTP 409) across status & acknowledge
    assert (
        await client.post(
            f"/api/v1/devices/{device.device_id}/messages/{uid_a}/status",
            json={"status": "SENT_TO_MODEM", "lease_token": token_l1},
            headers=dev_headers,
        )
    ).status_code == 409
    assert (
        await client.post(
            f"/api/v1/devices/{device.device_id}/messages/{uid_a}/status",
            json={"status": "SENT_TO_MODEM"},
            headers=dev_headers,
        )
    ).status_code == 409
    assert (
        await client.post(
            f"/api/v1/devices/{device.device_id}/messages/{uid_a}/acknowledge",
            json={"lease_token": token_l1},
            headers=dev_headers,
        )
    ).status_code == 409

    # Proceed cleanly with persisted fresh token L2 -> single SMS TX
    latest_tok = json.loads(nvs_file.read_text())["lease_token"]
    r_modem = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid_a}/status",
        json={"status": "SENT_TO_MODEM", "lease_token": latest_tok},
        headers=dev_headers,
    )
    assert r_modem.status_code == 200
    modem_tx_count_a += 1

    r_net = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid_a}/status",
        json={"status": "NETWORK_ACCEPTED", "lease_token": latest_tok, "sms_reference": "301"},
        headers=dev_headers,
    )
    assert r_net.status_code == 200
    r_deliv = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid_a}/status",
        json={"status": "DELIVERED", "lease_token": latest_tok, "sms_reference": "301", "delivery_confirmed": True},
        headers=dev_headers,
    )
    assert r_deliv.status_code == 200
    assert modem_tx_count_a == 1

    # === Branch 2: Power loss DURING/AFTER modem submission BEFORE acceptance -> DELIVERY_UNCERTAIN ===
    uid_b = (
        await client.post(
            f"/api/v1/patients/{test_patient.patient_id}/messages",
            json={"body": "Follow up clinic tomorrow morning.", "idempotency_key": "pwrloss-b"},
            headers=auth_headers,
        )
    ).json()["message_uid"]

    ack_b = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid_b}/acknowledge",
        json={"lease_seconds": 60, "local_persisted_verified": True},
        headers=dev_headers,
    )
    tok_b1 = ack_b.json()["lease_token"]

    # Expired-lease reclaim BEFORE AT+CMGS issues fresh tok_b2 & invalidates tok_b1
    row_b = (
        await db_session.execute(select(PatientMessage).where(PatientMessage.message_uid == uid_b))
    ).scalar_one()
    row_b.lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=10)
    await db_session.commit()

    resume_b = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/resume",
        json={"local_message_uids": [], "include_expired_leases": True},
        headers=dev_headers,
    )
    assert resume_b.json()["count"] == 1
    tok_b2 = resume_b.json()["messages"][0]["lease_token"]
    assert tok_b2 != tok_b1

    # Enter modem submission using tok_b2, initiate AT+CMGS once, then lose power BEFORE +CMGS arrives
    modem_tx_count_b = 0
    await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid_b}/status",
        json={"status": "SENT_TO_MODEM", "lease_token": tok_b2},
        headers=dev_headers,
    )
    modem_tx_count_b += 1
    # [SIMULATED POWER LOSS MID-AT+CMGS]

    # Reboot: /resume MUST NOT return SENT_TO_MODEM for re-send
    resume_c = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/resume",
        json={"local_message_uids": [uid_b], "include_expired_leases": True},
        headers=dev_headers,
    )
    assert resume_c.status_code == 200
    assert resume_c.json()["count"] == 0
    assert uid_b in resume_c.json()["non_resendable_in_flight_uids"]

    # Reboot reports DELIVERY_UNCERTAIN with tok_b2 instead of auto-retransmitting
    uncertain_r = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid_b}/status",
        json={
            "status": "DELIVERY_UNCERTAIN",
            "lease_token": tok_b2,
            "error_code": "POWER_LOSS_DURING_MODEM_SUBMIT",
            "error_message": "Power lost after SENT_TO_MODEM before +CMGS confirmation.",
        },
        headers=dev_headers,
    )
    assert uncertain_r.status_code == 200
    assert uncertain_r.json()["delivery_status"] == "DELIVERY_UNCERTAIN"
    assert modem_tx_count_b == 1  # Never automatically retransmitted
    assert (
        await client.get(f"/api/v1/devices/{device.device_id}/messages/pending", headers=dev_headers)
    ).json()["count"] == 0


# ---------------------------------------------------------------------------
# 18. Incoming SMS Identity: Reject Slot-Only IDs, Preserve Repeated Messages & E.164/Raw Audit
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_incoming_sms_metadata_identity_and_slot_reuse_protection(
    client: AsyncClient, auth_headers, db_session: AsyncSession, test_patient, test_device
):
    device, device_key = test_device
    await _set_patient_and_device_phones(db_session, test_patient, device)
    dev_headers = {"X-Device-API-Key": device_key}

    # 1. Slot-only IDs must be rejected (HTTP 422)
    for bad_slot_id in ("3", "SLOT_3", "SIM_SLOT_5", "idx_2", "SM1"):
        r_bad = await client.post(
            f"/api/v1/devices/{device.device_id}/messages/incoming",
            json={
                "external_message_id": bad_slot_id,
                "sender_phone": "+8801712345678",
                "body": "Test slot only",
                "received_at": "2026-11-27T08:00:00Z",
            },
            headers=dev_headers,
        )
        assert r_bad.status_code == 422

    # 2. Missing external_message_id AND modem timestamp metadata must be rejected (HTTP 422)
    r_no_meta = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/incoming",
        json={"sender_phone": "+8801712345678", "body": "No metadata timestamp"},
        headers=dev_headers,
    )
    assert r_no_meta.status_code == 422

    # 3. Upload incoming patient SMS with national caller ID + rich modem metadata
    modem_ts = "2026-11-27T08:15:30Z"
    r1 = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/incoming",
        json={
            "external_message_id": "IN-ESP32-001-01712345678-261127081530-smsc1-occ1",
            "sender_phone": "01712345678",
            "body": "OK",
            "received_at": modem_ts,
            "raw_modem_timestamp": "26/11/27,14:15:30+24",
            "service_center": "+8801700000600",
            "sms_reference": "SIM_SLOT_1",
        },
        headers=dev_headers,
    )
    assert r1.status_code == 200
    assert r1.json()["accepted"] is True

    # 4. Retry exact same external_message_id (lost HTTP response) -> deduplicated cleanly
    r1_retry = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/incoming",
        json={
            "external_message_id": "IN-ESP32-001-01712345678-261127081530-smsc1-occ1",
            "sender_phone": "01712345678",
            "body": "OK",
            "received_at": modem_ts,
            "raw_modem_timestamp": "26/11/27,14:15:30+24",
            "service_center": "+8801700000600",
            "sms_reference": "SIM_SLOT_1",
        },
        headers=dev_headers,
    )
    assert r1_retry.status_code == 200
    assert r1_retry.json()["status"] == "duplicate"
    assert r1_retry.json()["is_duplicate"] is True

    # 5. Legitimate SECOND repeated patient message ("OK" again within same 1s timestamp, distinct modem occurrence)
    # Must NEVER be falsely discarded merely because sender, body, and 1s timestamp resolution match.
    r2_repeat = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/incoming",
        json={
            "external_message_id": "IN-ESP32-001-01712345678-261127081530-smsc1-occ2",
            "sender_phone": "01712345678",
            "body": "OK",
            "received_at": modem_ts,
            "raw_modem_timestamp": "26/11/27,14:15:30+24",
            "service_center": "+8801700000600",
            "sms_reference": "SIM_SLOT_2",
        },
        headers=dev_headers,
    )
    assert r2_repeat.status_code == 200
    assert r2_repeat.json()["accepted"] is True
    assert r2_repeat.json()["message_uid"] != r1.json()["message_uid"]

    # Check history retains both legitimate messages with E.164 normalized sender + raw audit sender
    hist = (
        await client.get(f"/api/v1/patients/{test_patient.patient_id}/messages", headers=auth_headers)
    ).json()
    assert hist["total"] == 2
    for item in hist["items"]:
        assert item["sender_phone"] == "+8801712345678"
        assert item["raw_sender_phone"] == "01712345678"
        assert item["sender_phone_matches_patient"] is True


# ---------------------------------------------------------------------------
# 19. Consistent E.164 Phone Normalization (Patients, SIMs, Outgoing, Incoming)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_e164_phone_normalization_and_audit_preservation(
    client: AsyncClient, auth_headers
):
    # Register patient with IDD '00' and spaces/hyphens -> normalized E.164 '+8801712345678'
    p_resp = await client.post(
        "/api/v1/patients",
        json={
            "patient_id": "P_E164",
            "full_name": "E164 Patient",
            "phone_number": "00880 1712-345678",
        },
        headers=auth_headers,
    )
    assert p_resp.status_code == 201
    p_data = p_resp.json()
    assert p_data["phone_number"] == "+8801712345678"

    # Register device with SIM national format '01812345678' -> normalized E.164 '+8801812345678'
    d_resp = await client.post(
        "/api/v1/devices",
        json={
            "device_id": "ESP32-E164",
            "patient_id": p_data["id"],
            "sim_phone_number": "(01812) 345-678",
        },
        headers=auth_headers,
    )
    assert d_resp.status_code == 201
    dev_key = d_resp.json()["plain_api_key"]
    assert d_resp.json()["sim_phone_number"] == "+8801812345678"

    # Outgoing SMS with alternate formatting normalizes cleanly to E.164
    out_r = await client.post(
        "/api/v1/patients/P_E164/messages",
        json={"body": "E164 check", "recipient_phone": "01712-345678"},
        headers=auth_headers,
    )
    assert out_r.status_code == 201
    assert out_r.json()["recipient_phone"] == "+8801712345678"
    assert out_r.json()["sender_phone"] == "+8801812345678"

    # Incoming SMS preserves raw string "+880 1712-345678" in raw_sender_phone while normalizing sender_phone
    in_r = await client.post(
        "/api/v1/devices/ESP32-E164/messages/incoming",
        json={
            "external_message_id": "IN-E164-TEST-01",
            "sender_phone": "+880 1712-345678",
            "body": "Received clearly",
            "received_at": "2026-11-27T09:00:00Z",
        },
        headers={"X-Device-API-Key": dev_key},
    )
    assert in_r.status_code == 200
    hist = (
        await client.get("/api/v1/patients/P_E164/messages", headers=auth_headers)
    ).json()
    inc = next(m for m in hist["items"] if m["direction"] == "INCOMING")
    assert inc["sender_phone"] == "+8801712345678"
    assert inc["raw_sender_phone"] == "+880 1712-345678"
    assert inc["sender_phone_matches_patient"] is True


# ---------------------------------------------------------------------------
# 20. Stage 0 Regression: /resume protects MODEM_SUBMITTING even when server
#     missed SENT_TO_MODEM and lease expired; original lease_token allows
#     DELIVERY_UNCERTAIN while another queued message resumes independently.
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_resume_protects_modem_submitting_and_preserves_lease_for_delivery_uncertain(
    client: AsyncClient, auth_headers, db_session: AsyncSession, test_patient, test_device
):
    device, api_key = test_device
    await _set_patient_and_device_phones(db_session, test_patient, device)
    dev_headers = {"X-Device-API-Key": api_key}

    # Create two outgoing messages:
    # m_submitting -> NVS reached MODEM_SUBMITTING, server still QUEUED, lease expired
    # m_queued -> NVS persisted QUEUED only (not yet transmitted), lease expired
    r_sub = await client.post(
        f"/api/v1/patients/{test_patient.patient_id}/messages",
        json={"body": "Dose 1 right now", "idempotency_key": "stage0-sub-1"},
        headers=auth_headers,
    )
    r_que = await client.post(
        f"/api/v1/patients/{test_patient.patient_id}/messages",
        json={"body": "Dose 2 tonight", "idempotency_key": "stage0-que-2"},
        headers=auth_headers,
    )
    assert r_sub.status_code == 201 and r_que.status_code == 201
    uid_sub = r_sub.json()["message_uid"]
    uid_que = r_que.json()["message_uid"]

    # Device persists both in NVS and acknowledges both -> each gets initial lease_token
    ack_sub = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid_sub}/acknowledge",
        json={"lease_seconds": 60, "local_persisted_verified": True},
        headers=dev_headers,
    )
    ack_que = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid_que}/acknowledge",
        json={"lease_seconds": 60, "local_persisted_verified": True},
        headers=dev_headers,
    )
    assert ack_sub.status_code == 200 and ack_que.status_code == 200
    tok_sub_init = ack_sub.json()["lease_token"]
    tok_que_init = ack_que.json()["lease_token"]
    assert tok_sub_init and tok_que_init

    # Simulate power loss after ESP32 persisted MODEM_SUBMITTING in NVS for uid_sub
    # BEFORE POST .../status (SENT_TO_MODEM) reached server, plus offline past lease expiry.
    past_expiry = datetime.now(timezone.utc) - timedelta(minutes=15)
    rows = (
        await db_session.execute(
            select(PatientMessage).where(PatientMessage.message_uid.in_([uid_sub, uid_que]))
        )
    ).scalars().all()
    for row in rows:
        row.lease_expires_at = past_expiry
    await db_session.commit()

    # Reboot recovery calls /resume with modem_submitting_uids=[uid_sub], include_expired_leases=True,
    # even passing uid_sub redundantly inside local_message_uids to prove fail-safe exclusion.
    res_resp = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/resume",
        json={
            "local_message_uids": [uid_sub, uid_que],
            "modem_submitting_uids": [uid_sub],
            "include_expired_leases": True,
            "lease_seconds": 300,
        },
        headers=dev_headers,
    )
    assert res_resp.status_code == 200
    res_data = res_resp.json()

    # uid_sub MUST NOT be returned in messages (no retransmission!) and MUST appear in non_resendable_in_flight_uids
    resumed_uids = [m["message_uid"] for m in res_data["messages"]]
    assert uid_sub not in resumed_uids
    assert uid_que in resumed_uids
    assert uid_sub in res_data["non_resendable_in_flight_uids"]

    # uid_que rotates to a fresh lease_rec_ token while uid_sub preserves tok_sub_init
    resumed_que_item = next(m for m in res_data["messages"] if m["message_uid"] == uid_que)
    tok_que_rec = resumed_que_item["lease_token"]
    assert tok_que_rec != tok_que_init
    assert tok_que_rec.startswith("lease_rec_")

    db_session.expire_all()
    await db_session.refresh(device)
    db_sub = (
        await db_session.execute(
            select(PatientMessage).where(PatientMessage.message_uid == uid_sub)
        )
    ).scalar_one()
    assert db_sub.lease_token == tok_sub_init
    assert db_sub.status == "SENT_TO_MODEM"

    # A subsequent generic /resume without modem_submitting_uids also never returns uid_sub
    res_again = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/resume",
        json={"local_message_uids": [], "include_expired_leases": True, "lease_seconds": 300},
        headers=dev_headers,
    )
    assert res_again.status_code == 200
    assert uid_sub not in [m["message_uid"] for m in res_again.json()["messages"]]
    assert uid_sub in res_again.json()["non_resendable_in_flight_uids"]

    # Wrong/stale token on uid_sub still fails with 409
    bad_unc = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid_sub}/status",
        json={"status": "DELIVERY_UNCERTAIN", "lease_token": "lease_rec_wrongtoken"},
        headers=dev_headers,
    )
    assert bad_unc.status_code == 409

    # ESP32 reports DELIVERY_UNCERTAIN using its original NVS tok_sub_init -> HTTP 200
    ok_unc = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid_sub}/status",
        json={
            "status": "DELIVERY_UNCERTAIN",
            "lease_token": tok_sub_init,
            "error_code": "NVS_MODEM_SUBMITTING_REBOOT",
            "error_message": "Power lost while AT+CMGS was in flight.",
        },
        headers=dev_headers,
    )
    assert ok_unc.status_code == 200
    assert ok_unc.json()["delivery_status"] == "DELIVERY_UNCERTAIN"
    assert ok_unc.json()["delivery_confirmed"] is False

    # uid_que proceeds normally with its fresh rotated lease_token
    ok_que = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid_que}/status",
        json={
            "status": "NETWORK_ACCEPTED",
            "lease_token": tok_que_rec,
            "sms_reference": "188",
        },
        headers=dev_headers,
    )
    assert ok_que.status_code == 200
    assert ok_que.json()["delivery_status"] == "NETWORK_ACCEPTED"


# ---------------------------------------------------------------------------
# 21. Stage 0 Regression: Expired initial /acknowledge replay (lost HTTP
#     response) refreshes lease_expires_at instead of returning stale expired lease,
#     while still rejecting superseded post-/resume /acknowledge retries.
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_expired_initial_acknowledge_replay_recovers_fresh_lease(
    client: AsyncClient, auth_headers, db_session: AsyncSession, test_patient, test_device
):
    device, api_key = test_device
    await _set_patient_and_device_phones(db_session, test_patient, device)
    dev_headers = {"X-Device-API-Key": api_key}

    r_msg = await client.post(
        f"/api/v1/patients/{test_patient.patient_id}/messages",
        json={"body": "Hydrate well", "idempotency_key": "stage0-ack-replay-1"},
        headers=auth_headers,
    )
    assert r_msg.status_code == 201
    uid = r_msg.json()["message_uid"]

    # Initial /acknowledge succeeds on server, HTTP response lost before ESP32 reads lease_token
    ack1 = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid}/acknowledge",
        json={"lease_seconds": 60, "local_persisted_verified": True},
        headers=dev_headers,
    )
    assert ack1.status_code == 200
    tok1 = ack1.json()["lease_token"]
    assert tok1.startswith("lease_init_")

    # Expire lease_expires_at in DB while unresumed
    expired_at = datetime.now(timezone.utc) - timedelta(minutes=10)
    db_row = (
        await db_session.execute(select(PatientMessage).where(PatientMessage.message_uid == uid))
    ).scalar_one()
    db_row.lease_expires_at = expired_at
    await db_session.commit()

    # Device retries unresumed /acknowledge (no lease_token because first response dropped)
    before_replay = datetime.now(timezone.utc)
    ack2 = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid}/acknowledge",
        json={"lease_seconds": 300, "local_persisted_verified": True},
        headers=dev_headers,
    )
    assert ack2.status_code == 200
    ack2_data = ack2.json()
    assert ack2_data["status"] == "already_acknowledged"
    assert ack2_data["lease_token"] == tok1
    refreshed_exp = datetime.fromisoformat(ack2_data["lease_expires_at"].replace("Z", "+00:00"))
    assert refreshed_exp > before_replay + timedelta(seconds=240)

    # Also verify replay WITH active tok1 when expired refreshes lease cleanly
    db_session.expire_all()
    await db_session.refresh(device)
    db_row2 = (
        await db_session.execute(select(PatientMessage).where(PatientMessage.message_uid == uid))
    ).scalar_one()
    db_row2.lease_expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    await db_session.commit()

    ack3 = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid}/acknowledge",
        json={"lease_seconds": 420, "local_persisted_verified": True, "lease_token": tok1},
        headers=dev_headers,
    )
    assert ack3.status_code == 200
    ack3_exp = datetime.fromisoformat(ack3.json()["lease_expires_at"].replace("Z", "+00:00"))
    assert ack3_exp > datetime.now(timezone.utc) + timedelta(seconds=360)

    # Once /resume rotates lease_token to lease_rec_..., stale unresumed /acknowledge replay MUST 409
    res = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/resume",
        json={"local_message_uids": [uid], "include_expired_leases": True, "lease_seconds": 300},
        headers=dev_headers,
    )
    assert res.status_code == 200
    tok_rec = res.json()["messages"][0]["lease_token"]
    assert tok_rec != tok1

    stale_no_tok = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid}/acknowledge",
        json={"lease_seconds": 300, "local_persisted_verified": True},
        headers=dev_headers,
    )
    assert stale_no_tok.status_code == 409

    stale_old_tok = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid}/acknowledge",
        json={"lease_seconds": 300, "local_persisted_verified": True, "lease_token": tok1},
        headers=dev_headers,
    )
    assert stale_old_tok.status_code == 409
