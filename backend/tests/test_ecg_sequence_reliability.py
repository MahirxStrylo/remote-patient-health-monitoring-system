"""
tests/test_ecg_sequence_reliability.py
Simulation & static verification tests for the isolated ESP32 ECG sequence-number fix:
1. Static check that firmware Core 0 assigns monotonic sequence numbers and sessionId-scoped batchIds,
   advances captureSequence even on telemetryQueue overflow, and Core 1 never mutates sequence numbers.
2. End-to-end discrete-time simulation against POST /api/v1/ingest + reconstruct_ecg_timeline proving
   3-7 second GPRS upload latency causes zero shared batchIds/sequences and zero silent sample loss.
3. End-to-end simulation proving 20-batch queue overflow produces detectable missing sequence numbers
   while preserving exact physical time alignment across gaps and unique batchIds across device reboots.
"""
from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re

import pytest
from httpx import AsyncClient


FIRMWARE_PATH = Path(__file__).resolve().parents[2] / "firmware" / "esp32_health_monitor" / "esp32_health_monitor.ino"


def _simulate_esp32_producer_consumer(
    session_id: str,
    upload_durations_sec: list[int],
    total_capture_seconds: int,
    queue_capacity: int = 20,
    samples_per_batch: int = 250,
    start_time: datetime | None = None,
    retransmit_lost_ack_on_seqs: set[int] | None = None,
) -> dict:
    """
    Faithful 1-Hz discrete-time model of patched ESP32 Core 0 samplingTask + Core 1 transmissionTask:
    - Core 0 produces 1 batch every second, stamps monotonic capture_sequence & `<sessionId>-B<seq>`,
      pushes non-blockingly into bounded FIFO (`queue_capacity=20`), and ALWAYS increments capture_sequence.
    - Core 1 pops head batch into `pending_batch`, holds exact `(batch_id, sequence_number)` across slow
      uploads / retries, and optionally replays exact batch on simulated lost HTTP ACK.
    """
    t0 = start_time or datetime(2026, 11, 27, 6, 0, 0, tzinfo=timezone.utc)
    queue: deque[dict] = deque()
    overflow_sequences: list[int] = []
    captured_batches: list[dict] = []
    transmitted_attempts: list[dict] = []

    capture_sequence = 1
    max_queue_depth = 0
    core1_busy_remaining = 0
    pending_batch: dict | None = None
    upload_idx = 0
    lost_ack_seqs = set(retransmit_lost_ack_on_seqs or set())

    def _dequeue_if_idle() -> None:
        nonlocal pending_batch, upload_idx, core1_busy_remaining
        if pending_batch is None and len(queue) > 0:
            pending_batch = queue.popleft()
            dur = (
                upload_durations_sec[upload_idx]
                if upload_idx < len(upload_durations_sec)
                else 4
            )
            upload_idx += 1
            core1_busy_remaining = dur

    # Step second-by-second until all captures are produced and all queued batches drain
    sec = 0
    while sec < total_capture_seconds or pending_batch is not None or len(queue) > 0:
        _dequeue_if_idle()

        # Core 0: every 1 second during active capture window, produce one 250-sample batch
        if sec < total_capture_seconds:
            seq = capture_sequence
            batch = {
                "sequence_number": seq,
                "batch_id": f"{session_id}-B{seq}",
                "session_id": session_id,
                "recorded_at": (t0 + timedelta(seconds=sec)).isoformat(),
                "ecg_samples": [500 + (seq % 100)] * samples_per_batch,
            }
            captured_batches.append(batch)

            if len(queue) < queue_capacity:
                queue.append(batch)
                if len(queue) > max_queue_depth:
                    max_queue_depth = len(queue)
            else:
                overflow_sequences.append(seq)

            # Unconditional increment even when queue overflows
            capture_sequence += 1

        _dequeue_if_idle()

        # Advance 1 second of Core 1 GPRS upload work
        if pending_batch is not None:
            core1_busy_remaining -= 1
            if core1_busy_remaining <= 0:
                transmitted_attempts.append(pending_batch)
                seq_num = pending_batch["sequence_number"]
                if seq_num in lost_ack_seqs:
                    # Simulate lost HTTP ACK: keep identical pending_batch and retransmit next (3s retry)
                    lost_ack_seqs.remove(seq_num)
                    core1_busy_remaining = 3
                else:
                    pending_batch = None

        sec += 1
        if sec > 5000:
            raise RuntimeError("Simulation safety limit exceeded")

    return {
        "captured_batches": captured_batches,
        "transmitted_attempts": transmitted_attempts,
        "overflow_sequences": overflow_sequences,
        "max_queue_depth": max_queue_depth,
        "final_capture_sequence": capture_sequence,
    }


def test_firmware_ecg_sequence_patch_static_invariants():
    src = FIRMWARE_PATH.read_text(encoding="utf-8")

    # Old broken shared globalSequence pattern must be completely gone
    assert "globalSequence" not in src

    samp_match = re.search(r"void samplingTask\(void\* pvParameters\)\s*\{(.*?)\n\}", src, flags=re.S)
    tx_match = re.search(r"void transmissionTask\(void\* pvParameters\)\s*\{(.*?)\n\}", src, flags=re.S)
    assert samp_match is not None and tx_match is not None

    samp_body = samp_match.group(1)
    tx_body = tx_match.group(1)

    # Core 0 stamps captureSequence & includes sessionId in batchId
    assert "unsigned long captureSequence = 1;" in samp_body
    assert 'snprintf(activeBatch.batchId, sizeof(activeBatch.batchId), "%s-B%lu", sessionId, captureSequence);' in samp_body
    assert "activeBatch.sequenceNumber = captureSequence;" in samp_body

    # captureSequence++ must occur OUTSIDE the xQueueSend failure branch so gaps remain detectable
    overflow_then_inc = re.search(
        r"if\s*\(xQueueSend\(telemetryQueue,\s*&activeBatch,\s*0\)\s*!=\s*pdPASS\)\s*\{.*?\}\s*.*?\bcaptureSequence\+\+;",
        samp_body,
        flags=re.S,
    )
    assert overflow_then_inc is not None

    # Core 1 must never increment or overwrite sequenceNumber/batchId
    assert "captureSequence" not in tx_body
    assert "sequenceNumber++" not in tx_body


@pytest.mark.asyncio
async def test_slow_3_to_7s_gprs_upload_preserves_unique_batch_ids_and_sequences(
    client: AsyncClient, auth_headers, test_device, test_patient
):
    device, dev_key = test_device
    session_id = "SES-ESP32-001-3B7A9C10"

    # 12 one-second batches while slow GPRS uploads take 3-7s each + one lost ACK on seq 3
    sim = _simulate_esp32_producer_consumer(
        session_id=session_id,
        upload_durations_sec=[4, 6, 3, 7, 5, 4, 6, 3, 5, 4, 7, 4],
        total_capture_seconds=12,
        queue_capacity=20,
        retransmit_lost_ack_on_seqs={3},
    )

    assert sim["overflow_sequences"] == []
    assert sim["max_queue_depth"] <= 20

    # Every distinct captured batch must have strictly unique batch_id and sequence_number
    captured_ids = [b["batch_id"] for b in sim["captured_batches"]]
    captured_seqs = [b["sequence_number"] for b in sim["captured_batches"]]
    assert len(set(captured_ids)) == 12
    assert captured_seqs == list(range(1, 13))

    # 12 original sends + 1 identical retry on seq 3 = 13 HTTP uploads
    assert len(sim["transmitted_attempts"]) == 13

    seen_seq3 = 0
    accepted_count = 0
    duplicate_count = 0
    for batch in sim["transmitted_attempts"]:
        resp = await client.post(
            "/api/v1/ingest",
            json={
                "device_id": device.device_id,
                "patient_id": test_patient.patient_id,
                "session_id": session_id,
                "batch_id": batch["batch_id"],
                "sequence_number": batch["sequence_number"],
                "recorded_at": batch["recorded_at"],
                "ecg_sampling_rate_hz": 250,
                "ecg_unit": "adc_counts",
                "ecg_samples": batch["ecg_samples"],
                "lead_off": False,
                "is_simulated": True,
            },
            headers={"X-Device-API-Key": dev_key},
        )
        assert resp.status_code == 200
        body = resp.json()
        if batch["sequence_number"] == 3:
            seen_seq3 += 1
            if seen_seq3 == 1:
                assert body["status"] == "accepted"
            else:
                assert body["status"] == "duplicate"
                assert body["accepted_samples"] == 0
        else:
            assert body["status"] == "accepted"

        if body["status"] == "accepted":
            accepted_count += 1
        elif body["status"] == "duplicate":
            duplicate_count += 1
        assert body["missing_batches_detected"] == []

    assert accepted_count == 12
    assert duplicate_count == 1

    # Verify contiguous backend reconstruction: 12s * 250Hz = 3000 samples, zero gaps
    samples_resp = await client.get(
        f"/api/v1/ecg-recordings/{session_id}/samples",
        headers=auth_headers,
    )
    assert samples_resp.status_code == 200
    rec = samples_resp.json()
    assert rec["has_gaps"] is False
    assert rec["missing_sequences"] == []
    assert rec["sample_count"] == 3000
    assert len(rec["samples"]) == 3000
    assert None not in rec["samples"]


@pytest.mark.asyncio
async def test_queue_overflow_creates_detectable_missing_sequences_and_cross_reboot_isolation(
    client: AsyncClient, auth_headers, test_device, test_patient
):
    device, dev_key = test_device
    session_1 = "SES-ESP32-001-11223344"

    # Simulate a 24s GPRS outage while Core 0 captures 25 one-second batches:
    # - Batch 1 sits in Core 1 pending TX (24s outage/retries)
    # - Queue capacity=20 buffers seq 2..21 (total 21 batches survive)
    # - Seq 22, 23, 24 overflow full queue -> dropped while captureSequence still advances!
    # - Outage clears at t=24s so seq 25 succeeds into queue cleanly
    sim = _simulate_esp32_producer_consumer(
        session_id=session_1,
        upload_durations_sec=[24] + [1] * 30,
        total_capture_seconds=25,
        queue_capacity=20,
    )

    assert sim["max_queue_depth"] == 20
    assert sim["overflow_sequences"] == [22, 23, 24]
    assert sim["final_capture_sequence"] == 26
    uploaded_seqs = [b["sequence_number"] for b in sim["transmitted_attempts"]]
    assert uploaded_seqs == list(range(1, 22)) + [25]

    last_body = None
    for idx, batch in enumerate(sim["transmitted_attempts"]):
        resp = await client.post(
            "/api/v1/ingest",
            json={
                "device_id": device.device_id,
                "patient_id": test_patient.patient_id,
                "session_id": session_1,
                "batch_id": batch["batch_id"],
                "sequence_number": batch["sequence_number"],
                "recorded_at": batch["recorded_at"],
                "ecg_sampling_rate_hz": 250,
                "ecg_unit": "adc_counts",
                "ecg_samples": batch["ecg_samples"],
                "is_session_end": (idx == len(sim["transmitted_attempts"]) - 1),
                "is_simulated": True,
            },
            headers={"X-Device-API-Key": dev_key},
        )
        assert resp.status_code == 200
        last_body = resp.json()
        assert last_body["status"] == "accepted"

    # Server detects exact missing sequence numbers from queue overflow
    assert last_body is not None
    assert last_body["missing_batches_detected"] == [22, 23, 24]

    # Reconstructed ECG timeline preserves 25s physical duration (6250 samples) with None gaps for 22..24
    samples_resp = await client.get(
        f"/api/v1/ecg-recordings/{session_1}/samples",
        headers=auth_headers,
    )
    assert samples_resp.status_code == 200
    rec = samples_resp.json()
    assert rec["has_gaps"] is True
    assert rec["missing_sequences"] == [22, 23, 24]
    assert len(rec["samples"]) == 25 * 250
    assert rec["samples"][21 * 250 : 24 * 250] == [None] * (3 * 250)
    assert rec["samples"][24 * 250] is not None

    # Simulated device reboot: new random session_id starts captureSequence back at 1 on same device_id.
    # Because sessionId is included in batchId, DeviceUpload(device_id, batch_id) does NOT collide.
    session_2 = "SES-ESP32-001-AABBCCDD"
    reboot_resp = await client.post(
        "/api/v1/ingest",
        json={
            "device_id": device.device_id,
            "patient_id": test_patient.patient_id,
            "session_id": session_2,
            "batch_id": f"{session_2}-B1",
            "sequence_number": 1,
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "ecg_sampling_rate_hz": 250,
            "ecg_unit": "adc_counts",
            "ecg_samples": [512] * 250,
            "is_simulated": True,
        },
        headers={"X-Device-API-Key": dev_key},
    )
    assert reboot_resp.status_code == 200
    assert reboot_resp.json()["status"] == "accepted"
    assert reboot_resp.json()["accepted_samples"] == 250
