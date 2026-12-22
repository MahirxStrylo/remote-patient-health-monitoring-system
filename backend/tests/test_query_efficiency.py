"""
tests/test_query_efficiency.py
Verify ORM relationship loading and dashboard queries do not cause
cascading egress spikes (e.g. pulling ecg_batches.samples_json on list endpoints).
"""
from datetime import datetime, timezone
import pytest
from httpx import AsyncClient
from sqlalchemy import event

from app.models.device import Device
from app.models.patient import Patient
from conftest import test_engine


def _capture_sql(statements: list[str]):
    def _listener(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)
    return _listener


@pytest.mark.asyncio
async def test_no_ecg_batch_cascade_on_metadata_and_list_endpoints(
    client: AsyncClient,
    auth_headers: dict,
    test_patient: Patient,
    test_device: tuple[Device, str],
):
    """Metadata, patient, device, and dashboard endpoints must never query ecg_batches."""
    device, api_key = test_device
    ingest_payload = {
        "device_id": device.device_id,
        "patient_id": test_patient.patient_id,
        "session_id": "SES-EFF-001",
        "batch_id": "BATCH-EFF-001",
        "sequence_number": 1,
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "ecg_sampling_rate_hz": 250,
        "ecg_samples": [2048] * 50,
        "heart_rate_bpm": 74.0,
        "spo2_percent": 98.0,
        "temperature_c": 36.7,
    }
    res = await client.post(
        "/api/v1/ingest",
        json=ingest_payload,
        headers={"X-Device-API-Key": api_key},
    )
    assert res.status_code == 200

    statements: list[str] = []
    listener = _capture_sql(statements)
    event.listen(test_engine.sync_engine, "before_cursor_execute", listener)
    try:
        # 1. Patient list must not cascade into ecg_batches or vital_readings history
        statements.clear()
        r_patients = await client.get("/api/v1/patients", headers=auth_headers)
        assert r_patients.status_code == 200
        assert len(statements) > 0
        assert not any("ecg_batches" in s.lower() for s in statements)
        assert not any("ecg_sessions" in s.lower() for s in statements)

        # 2. Device list must not cascade into ecg_batches or device_uploads
        statements.clear()
        r_devices = await client.get("/api/v1/devices", headers=auth_headers)
        assert r_devices.status_code == 200
        assert len(statements) > 0
        assert not any("ecg_batches" in s.lower() for s in statements)
        assert not any("device_uploads" in s.lower() for s in statements)

        # 3. Patient ECG recording list & session metadata must not pull ecg_batches
        statements.clear()
        r_ecg_list = await client.get(
            f"/api/v1/patients/{test_patient.patient_id}/ecg-recordings",
            headers=auth_headers,
        )
        assert r_ecg_list.status_code == 200
        assert len(statements) > 0
        assert not any("ecg_batches" in s.lower() for s in statements)

        statements.clear()
        r_ecg_meta = await client.get("/api/v1/ecg/sessions/SES-EFF-001", headers=auth_headers)
        assert r_ecg_meta.status_code == 200
        assert len(statements) > 0
        assert not any("ecg_batches" in s.lower() for s in statements)

        # 4. Samples endpoint fetches ecg_batches once and returns all 50 samples
        statements.clear()
        r_samples = await client.get("/api/v1/ecg/sessions/SES-EFF-001/samples", headers=auth_headers)
        assert r_samples.status_code == 200
        assert r_samples.json()["sample_count"] == 50
        batch_queries = [s for s in statements if "ecg_batches" in s.lower()]
        assert len(batch_queries) == 1

        # 5. Dashboard stats runs in <= 3 SELECT statements (auth + consolidated counts + audit feed)
        statements.clear()
        r_stats = await client.get("/api/v1/dashboard/stats", headers=auth_headers)
        assert r_stats.status_code == 200
        select_queries = [s for s in statements if s.lstrip().upper().startswith("SELECT")]
        assert 1 <= len(select_queries) <= 3
    finally:
        event.remove(test_engine.sync_engine, "before_cursor_execute", listener)
