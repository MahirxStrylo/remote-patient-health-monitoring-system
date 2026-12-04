"""
tests/test_prescriptions.py
Automated tests for doctor-to-patient prescription creation, device inbox polling,
and patient acknowledgement flow.
"""
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.mark.asyncio
async def test_create_and_fetch_prescription(client: AsyncClient, auth_headers, test_patient, test_device):
    """Test doctor creates a prescription and verifies it via patient prescriptions endpoint."""
    device, _ = test_device
    payload = {
        "assessment": "Mild tachycardia checkup",
        "medication": "Metoprolol",
        "dosage": "25 mg",
        "frequency": "Once daily",
        "duration": "7 days",
        "instructions": "Take in the morning with water.",
        "follow_up_date": "2026-12-01",
    }
    resp = await client.post(
        f"/api/v1/patients/{test_patient.patient_id}/prescriptions",
        json=payload,
        headers=auth_headers,
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["medication"] == "Metoprolol"
    assert data["dosage"] == "25 mg"
    assert data["status"] == "Pending"
    assert data["patient_code"] == test_patient.patient_id
    assert data["device_code"] == device.device_id
    rx_id = data["id"]

    # List patient prescriptions
    list_resp = await client.get(
        f"/api/v1/patients/{test_patient.patient_id}/prescriptions",
        headers=auth_headers,
    )
    assert list_resp.status_code == 200
    rx_list = list_resp.json()
    assert any(rx["id"] == rx_id for rx in rx_list)

    # List all prescriptions endpoint
    all_resp = await client.get("/api/v1/prescriptions", headers=auth_headers)
    assert all_resp.status_code == 200
    all_data = all_resp.json()
    assert all_data["total"] >= 1
    assert any(rx["id"] == rx_id for rx in all_data["items"])


@pytest.mark.asyncio
async def test_device_inbox_and_acknowledge_lifecycle(client: AsyncClient, auth_headers, test_patient, test_device):
    """Test the complete IoT device inbox polling and patient acknowledgement lifecycle."""
    device, plain_key = test_device
    device_headers = {"X-Device-API-Key": plain_key}

    # 1. Doctor creates prescription
    rx_payload = {
        "assessment": "Routine follow-up",
        "medication": "Sample Medicine A",
        "dosage": "1 tablet",
        "frequency": "Twice daily",
        "duration": "5 days",
        "instructions": "Take after meals",
        "follow_up_date": "2026-11-27",
    }
    create_resp = await client.post(
        f"/api/v1/patients/{test_patient.patient_id}/prescriptions",
        json=rx_payload,
        headers=auth_headers,
    )
    assert create_resp.status_code == 201
    rx_id = create_resp.json()["id"]

    # 2. Device polls inbox -> message returned, status transitions to Delivered
    inbox_resp = await client.get(
        f"/api/v1/devices/{device.device_id}/inbox",
        headers=device_headers,
    )
    assert inbox_resp.status_code == 200
    inbox_data = inbox_resp.json()
    messages = inbox_data["messages"]
    assert any(m["id"] == rx_id for m in messages)
    target_msg = next(m for m in messages if m["id"] == rx_id)
    assert target_msg["medication"] == "Sample Medicine A"
    assert target_msg["dosage"] == "1 tablet"

    # Verify status in doctor listing is now Delivered
    list_resp = await client.get("/api/v1/prescriptions", headers=auth_headers)
    delivered_rx = next(rx for rx in list_resp.json()["items"] if rx["id"] == rx_id)
    assert delivered_rx["status"] == "Delivered"
    assert delivered_rx["delivered_at"] is not None

    # 3. Patient presses CONFIRM button -> Device sends acknowledgement
    ack_resp = await client.post(
        f"/api/v1/devices/{device.device_id}/acknowledge",
        json={"message_id": rx_id},
        headers=device_headers,
    )
    assert ack_resp.status_code == 200
    ack_data = ack_resp.json()
    assert ack_data["status"] == "success"
    assert ack_data["message_id"] == rx_id

    # 4. Verify status in doctor listing is now Acknowledged
    list_resp2 = await client.get("/api/v1/prescriptions", headers=auth_headers)
    acked_rx = next(rx for rx in list_resp2.json()["items"] if rx["id"] == rx_id)
    assert acked_rx["status"] == "Acknowledged"
    assert acked_rx["acknowledged_at"] is not None

    # 5. Device polls inbox again -> acknowledged message is cleared
    inbox_resp2 = await client.get(
        f"/api/v1/devices/{device.device_id}/inbox",
        headers=device_headers,
    )
    assert inbox_resp2.status_code == 200
    assert not any(m["id"] == rx_id for m in inbox_resp2.json()["messages"])


@pytest.mark.asyncio
async def test_acknowledge_nonexistent_message(client: AsyncClient, test_device):
    """Test acknowledging an invalid message ID returns 404 when authenticated."""
    device, plain_key = test_device
    resp = await client.post(
        f"/api/v1/devices/{device.device_id}/acknowledge",
        json={"message_id": 999999},
        headers={"X-Device-API-Key": plain_key},
    )
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# Security & Authentication Tests for Prescription Device Endpoints
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_prescription_endpoints_missing_auth(client: AsyncClient, test_device):
    """Calling device inbox or acknowledge without X-Device-API-Key returns 422."""
    device, _ = test_device

    # Missing header on inbox
    r_inbox = await client.get(f"/api/v1/devices/{device.device_id}/inbox")
    assert r_inbox.status_code == 422

    # Missing header on acknowledge
    r_ack = await client.post(
        f"/api/v1/devices/{device.device_id}/acknowledge",
        json={"message_id": 1},
    )
    assert r_ack.status_code == 422


@pytest.mark.asyncio
async def test_prescription_endpoints_invalid_auth(client: AsyncClient, test_device):
    """Calling device inbox or acknowledge with invalid API key returns 401."""
    device, _ = test_device
    bad_headers = {"X-Device-API-Key": "rhm_0000000000000000_invalidentropysecretkey"}

    r_inbox = await client.get(
        f"/api/v1/devices/{device.device_id}/inbox",
        headers=bad_headers,
    )
    assert r_inbox.status_code == 401

    r_ack = await client.post(
        f"/api/v1/devices/{device.device_id}/acknowledge",
        json={"message_id": 1},
        headers=bad_headers,
    )
    assert r_ack.status_code == 401


@pytest.mark.asyncio
async def test_prescription_endpoints_revoked_key(
    client: AsyncClient, auth_headers, test_device
):
    """Calling prescription endpoints with a revoked API key returns 401."""
    device, plain_key = test_device
    device_headers = {"X-Device-API-Key": plain_key}

    # Revoke key via doctor admin endpoint
    rev_resp = await client.post(
        f"/api/v1/devices/{device.device_id}/revoke-key",
        headers=auth_headers,
    )
    assert rev_resp.status_code == 200

    # Poll inbox with revoked key -> 401
    r_inbox = await client.get(
        f"/api/v1/devices/{device.device_id}/inbox",
        headers=device_headers,
    )
    assert r_inbox.status_code == 401

    # Send acknowledge with revoked key -> 401
    r_ack = await client.post(
        f"/api/v1/devices/{device.device_id}/acknowledge",
        json={"message_id": 1},
        headers=device_headers,
    )
    assert r_ack.status_code == 401


@pytest.mark.asyncio
async def test_prescription_endpoints_cross_device_access(
    client: AsyncClient, db_session: AsyncSession, test_device
):
    """Device A's API key attempting to access Device B's inbox/acknowledge returns 403 Forbidden."""
    device_a, key_a = test_device

    # Create second device B
    from app.models.device import Device
    from app.security.device_auth import generate_device_api_key, hash_device_api_key

    full_k_b, kid_b, pref_b, sec_b = generate_device_api_key()
    device_b = Device(
        device_id="ESP32-002",
        description="Rural Clinic Device 2",
        patient_id=None,
        api_key_id=kid_b,
        api_key_prefix=pref_b,
        api_key_hash=hash_device_api_key(sec_b),
        is_active=True,
    )
    db_session.add(device_b)
    await db_session.commit()

    # Device A key accessing Device B inbox -> 403
    r_inbox_cross = await client.get(
        f"/api/v1/devices/{device_b.device_id}/inbox",
        headers={"X-Device-API-Key": key_a},
    )
    assert r_inbox_cross.status_code == 403
    assert "Device identity mismatch" in r_inbox_cross.json()["detail"]

    # Device A key acknowledging Device B prescription -> 403
    r_ack_cross = await client.post(
        f"/api/v1/devices/{device_b.device_id}/acknowledge",
        json={"message_id": 1},
        headers={"X-Device-API-Key": key_a},
    )
    assert r_ack_cross.status_code == 403
    assert "Device identity mismatch" in r_ack_cross.json()["detail"]


@pytest.mark.asyncio
async def test_prescription_sms_bridge_send_true_and_false(
    client: AsyncClient, auth_headers, db_session: AsyncSession, test_patient, test_device
):
    """
    Creating a prescription with send_sms=True (default) formats and queues an
    outbound PatientMessage for SIM800L, while send_sms=False skips SMS queuing.
    """
    device, device_key = test_device
    test_patient.phone_number = "+8801712345678"
    device.sim_phone_number = "+8801898765432"
    await db_session.commit()

    # 1. send_sms=True queues matching outbound SMS
    rx1_resp = await client.post(
        f"/api/v1/patients/{test_patient.patient_id}/prescriptions",
        json={
            "assessment": "Hypertension follow-up",
            "medication": "Amlodipine 5mg",
            "dosage": "1 tablet",
            "frequency": "Once daily",
            "duration": "14 days",
            "instructions": "Take every morning",
            "follow_up_date": "2026-12-18",
            "send_sms": True,
        },
        headers=auth_headers,
    )
    assert rx1_resp.status_code == 201
    rx1_data = rx1_resp.json()
    assert rx1_data["sms_queued"] is True
    assert rx1_data["sms_message_ref"] is not None
    assert rx1_data["sms_error"] is None

    expected_sms = (
        "Rx: Amlodipine 5mg (1 tablet, Once daily, 14 days). "
        "Take every morning. Follow-up: 2026-12-18"
    )
    msgs_resp = await client.get(
        f"/api/v1/patients/{test_patient.patient_id}/messages",
        headers=auth_headers,
    )
    assert msgs_resp.status_code == 200
    items = msgs_resp.json()["items"]
    assert len(items) == 1
    assert items[0]["message_uid"] == rx1_data["sms_message_ref"]
    assert items[0]["direction"] == "OUTGOING"
    assert items[0]["status"] == "PENDING"
    assert items[0]["body"] == expected_sms

    # Device pending endpoint exposes the queued prescription SMS for AT+CMGS
    pend_resp = await client.get(
        f"/api/v1/devices/{device.device_id}/messages/pending",
        headers={"X-Device-API-Key": device_key},
    )
    assert pend_resp.status_code == 200
    assert pend_resp.json()["count"] == 1
    assert pend_resp.json()["messages"][0]["body"] == expected_sms

    # 2. send_sms=False creates prescription without queuing any SMS
    rx2_resp = await client.post(
        f"/api/v1/patients/{test_patient.patient_id}/prescriptions",
        json={
            "assessment": "Mild headache",
            "medication": "Paracetamol 500mg",
            "dosage": "1 tablet",
            "frequency": "As needed",
            "duration": "3 days",
            "send_sms": False,
        },
        headers=auth_headers,
    )
    assert rx2_resp.status_code == 201
    rx2_data = rx2_resp.json()
    assert rx2_data["sms_queued"] is False
    assert rx2_data["sms_message_ref"] is None
    assert rx2_data["sms_error"] is None

    msgs_resp2 = await client.get(
        f"/api/v1/patients/{test_patient.patient_id}/messages",
        headers=auth_headers,
    )
    assert msgs_resp2.status_code == 200
    assert msgs_resp2.json()["total"] == 1


@pytest.mark.asyncio
async def test_prescription_sms_bridge_resilient_when_prerequisites_missing(
    client: AsyncClient, auth_headers, db_session: AsyncSession, test_patient, test_device
):
    """
    If SMS queuing fails (missing patient phone or no active device), the Prescription
    record is STILL saved cleanly (HTTP 201) and returns sms_queued=False with sms_error.
    """
    device, _ = test_device
    # Case A: No phone_number registered on patient
    resp_no_phone = await client.post(
        f"/api/v1/patients/{test_patient.patient_id}/prescriptions",
        json={
            "assessment": "Fever check",
            "medication": "Paracetamol",
            "dosage": "500 mg",
            "frequency": "Twice daily",
            "duration": "3 days",
        },
        headers=auth_headers,
    )
    assert resp_no_phone.status_code == 201
    d1 = resp_no_phone.json()
    assert d1["medication"] == "Paracetamol"
    assert d1["sms_queued"] is False
    assert d1["sms_message_ref"] is None
    assert d1["sms_error"] and "phone_number" in d1["sms_error"]

    # Case B: Phone set, but assigned device is inactive
    test_patient.phone_number = "+8801712345678"
    device.is_active = False
    await db_session.commit()

    resp_no_dev = await client.post(
        f"/api/v1/patients/{test_patient.patient_id}/prescriptions",
        json={
            "assessment": "Follow-up",
            "medication": "ORS",
            "dosage": "1 sachet",
            "frequency": "After loose stool",
            "duration": "2 days",
            "instructions": "",
            "follow_up_date": "",
        },
        headers=auth_headers,
    )
    assert resp_no_dev.status_code == 201
    d2 = resp_no_dev.json()
    assert d2["medication"] == "ORS"
    assert d2["sms_queued"] is False
    assert d2["sms_error"] and "no active" in d2["sms_error"].lower()

    # Verify both prescriptions exist in patient's prescription history
    list_resp = await client.get(
        f"/api/v1/patients/{test_patient.patient_id}/prescriptions",
        headers=auth_headers,
    )
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 2
