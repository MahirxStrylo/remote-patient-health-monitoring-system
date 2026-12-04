"""
tests/test_multipart_sms.py
Step 1 comprehensive tests for PDU-mode multipart SMS backend tracking,
GSM-7/UCS-2 Unicode validation, idempotent segment updates, multi-criteria
+CDS disambiguation, segment-aware partial retry, DELIVERY_UNCERTAIN confirmation,
Alembic 003 SQLite upgrade/downgrade/upgrade preservation, and UI status parity.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from alembic import command
from alembic.config import Config
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.device import Device
from app.models.message import MessageSegment, PatientMessage
from app.models.patient import Patient
from app.utils.sms_encoding import plan_sms_segments
from migrations.migrate import migrate_006_multipart_sms_segments, run_migrations


REPO_ROOT = Path(__file__).resolve().parents[2]
ALEMBIC_INI = REPO_ROOT / "backend" / "alembic.ini"
FRONTEND_COMM_PAGE = REPO_ROOT / "frontend" / "src" / "pages" / "PatientCommunicationPage.tsx"
FRONTEND_TYPES = REPO_ROOT / "frontend" / "src" / "types" / "index.ts"


async def _setup_phones(db: AsyncSession, patient: Patient, device: Device) -> None:
    patient.phone_number = "+8801712345678"
    device.sim_phone_number = "+8801898765432"
    await db.commit()
    await db.refresh(patient)
    await db.refresh(device)


# ---------------------------------------------------------------------------
# 1. Unicode & GSM-7 Extension / Bangla UCS-2 Segment Planning + Validation
# ---------------------------------------------------------------------------
def test_sms_encoding_gsm7_extensions_and_bangla_ucs2():
    # Single GSM-7
    p1 = plan_sms_segments("A" * 160)
    assert p1.encoding == "GSM7" and p1.total_segments == 1 and p1.unit_count == 160

    # 161 GSM-7 splits into 2 UDH parts (153 + 8)
    p2 = plan_sms_segments("A" * 161)
    assert p2.encoding == "GSM7" and p2.total_segments == 2 and p2.segment_unit_counts == [153, 8]

    # Extension char (€) counts as 2 septets and must never split across boundary
    # 152 'A's + '€' = 154 septets -> must push '€' cleanly into segment 2 (152, 2)
    ext_body = ("A" * 152) + "€" + ("B" * 10)
    p_ext = plan_sms_segments(ext_body)
    assert p_ext.encoding == "GSM7"
    assert p_ext.segment_unit_counts == [152, 12]

    # Bangla BMP text uses standard GSM UCS-2 (70 single, 67 concat, 24 max for 1600 chars)
    bangla_short = "রোগীর জ্বর ও রক্তচাপ পরীক্ষা করুন।"
    p_bn_1 = plan_sms_segments(bangla_short)
    assert p_bn_1.encoding == "UCS2" and p_bn_1.total_segments == 1

    bangla_1600 = "ক" * 1600
    p_bn_max = plan_sms_segments(bangla_1600)
    assert p_bn_max.encoding == "UCS2" and p_bn_max.total_segments == 24
    assert sum(p_bn_max.segment_unit_counts) == 1600

    # Supplementary Unicode (> U+FFFF requiring UTF-16 surrogate pairs) rejected explicitly
    with pytest.raises(ValueError, match="non-BMP|surrogate"):
        plan_sms_segments("Take medicine \U0001F600")

    with pytest.raises(ValueError, match="1600"):
        plan_sms_segments("A" * 1601)


@pytest.mark.asyncio
async def test_api_accepts_bangla_1600_and_rejects_supplementary_unicode(
    client: AsyncClient, auth_headers, db_session: AsyncSession, test_patient, test_device
):
    device, api_key = test_device
    await _setup_phones(db_session, test_patient, device)

    # Reject emoji (> U+FFFF surrogate character)
    bad_resp = await client.post(
        f"/api/v1/patients/{test_patient.patient_id}/messages",
        json={"body": "Please reply \U0001F48A"},
        headers=auth_headers,
    )
    assert bad_resp.status_code == 422

    # Accept 1,600-char Bangla message verbatim with UCS2 + 24 segments
    bn_body = "ব" * 1600
    ok_resp = await client.post(
        f"/api/v1/patients/{test_patient.patient_id}/messages",
        json={"body": bn_body, "idempotency_key": "bn-max-1600"},
        headers=auth_headers,
    )
    assert ok_resp.status_code == 201
    data = ok_resp.json()
    assert data["body"] == bn_body
    assert len(data["body"]) == 1600
    assert data["sms_encoding"] == "UCS2"
    assert data["total_segments"] == 24
    assert data["concat_ref"] is not None
    assert len(data["segments"]) == 24

    # /pending returns full un-truncated body and segment metadata
    pend = await client.get(
        f"/api/v1/devices/{device.device_id}/messages/pending",
        headers={"X-Device-API-Key": api_key},
    )
    assert pend.status_code == 200
    item = pend.json()["messages"][0]
    assert item["body"] == bn_body
    assert item["total_segments"] == 24
    assert item["retry_segment_indices"] == list(range(1, 25))


# ---------------------------------------------------------------------------
# 2. Partial Acceptance, Server-Computed Counters, Duplicate Updates & MR Collisions
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_multipart_partial_acceptance_duplicate_segment_and_mr_collision(
    client: AsyncClient, auth_headers, db_session: AsyncSession, test_patient, test_device
):
    device, api_key = test_device
    await _setup_phones(db_session, test_patient, device)
    dev_headers = {"X-Device-API-Key": api_key}

    # 3-part GSM-7 message (> 306 septets -> 3 segments)
    msg_r = await client.post(
        f"/api/v1/patients/{test_patient.patient_id}/messages",
        json={"body": "D" * 340, "idempotency_key": "mp-3part-1"},
        headers=auth_headers,
    )
    assert msg_r.status_code == 201
    created = msg_r.json()
    uid = created["message_uid"]
    cref = created["concat_ref"]
    assert created["total_segments"] == 3
    assert cref is not None

    ack = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid}/acknowledge",
        headers=dev_headers,
    )
    tok = ack.json()["lease_token"]

    # Segment 1 & 2 accepted while parent stays SENT_TO_MODEM
    for idx, mr in [(1, "101"), (2, "102")]:
        r = await client.post(
            f"/api/v1/devices/{device.device_id}/messages/{uid}/status",
            json={
                "status": "SENT_TO_MODEM",
                "lease_token": tok,
                "segment_update": {
                    "segment_index": idx,
                    "total_segments": 3,
                    "encoding": "GSM7",
                    "concat_ref": cref,
                    "state": "NETWORK_ACCEPTED",
                    "sms_reference": mr,
                },
            },
            headers=dev_headers,
        )
        assert r.status_code == 200
        assert r.json()["segments_accepted"] == idx
        assert r.json()["segments_delivered"] == 0
        assert r.json()["has_partial_transmission"] is True

    # Cannot mark parent NETWORK_ACCEPTED prematurely with only 2/3 accepted
    premature_net = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid}/status",
        json={"status": "NETWORK_ACCEPTED", "lease_token": tok},
        headers=dev_headers,
    )
    assert premature_net.status_code == 422

    # Idempotent repeat on segment 2 with identical MR=102 succeeds cleanly
    dup_seg = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid}/status",
        json={
            "status": "SENT_TO_MODEM",
            "lease_token": tok,
            "segment_update": {
                "segment_index": 2,
                "state": "NETWORK_ACCEPTED",
                "sms_reference": "102",
            },
        },
        headers=dev_headers,
    )
    assert dup_seg.status_code == 200
    assert dup_seg.json()["segments_accepted"] == 2

    # Conflicting MR on segment 2 (102 -> 199) MUST reject with 409 Conflict
    mr_conflict = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid}/status",
        json={
            "status": "SENT_TO_MODEM",
            "lease_token": tok,
            "segment_update": {
                "segment_index": 2,
                "state": "NETWORK_ACCEPTED",
                "sms_reference": "199",
            },
        },
        headers=dev_headers,
    )
    assert mr_conflict.status_code == 409

    # Segment 3 accepted -> now 3/3 accepted -> parent NETWORK_ACCEPTED succeeds!
    final_acc = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid}/status",
        json={
            "status": "NETWORK_ACCEPTED",
            "lease_token": tok,
            "segment_update": {
                "segment_index": 3,
                "state": "NETWORK_ACCEPTED",
                "sms_reference": "103",
            },
        },
        headers=dev_headers,
    )
    assert final_acc.status_code == 200
    fa = final_acc.json()
    assert fa["delivery_status"] == "NETWORK_ACCEPTED"
    assert fa["segments_accepted"] == 3
    assert fa["segments_delivered"] == 0
    assert fa["has_partial_transmission"] is False
    assert fa["delivery_confirmed"] is False

    # Cannot mark parent DELIVERED when only 1/3 has +CDS
    premature_deliv = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid}/status",
        json={
            "status": "DELIVERED",
            "lease_token": tok,
            "delivery_confirmed": True,
            "segment_update": {
                "segment_index": 1,
                "state": "DELIVERED",
                "sms_reference": "101",
                "delivery_confirmed": True,
                "cds_status_code": 0,
            },
        },
        headers=dev_headers,
    )
    assert premature_deliv.status_code == 422


# ---------------------------------------------------------------------------
# 3. Partial +CDS Delivery, Ambiguous MR Collision, Hint Spoofing & Permanent +CDS Failure
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_cds_multi_criteria_disambiguation_partial_delivery_and_permanent_failure(
    client: AsyncClient, auth_headers, db_session: AsyncSession, test_patient, test_device
):
    device, api_key = test_device
    await _setup_phones(db_session, test_patient, device)
    dev_headers = {"X-Device-API-Key": api_key}

    # Create two 2-part messages to the same recipient where BOTH end up with MR=42 on seg 1
    m1 = (
        await client.post(
            f"/api/v1/patients/{test_patient.patient_id}/messages",
            json={"body": "M" * 200, "idempotency_key": "cds-msg-1"},
            headers=auth_headers,
        )
    ).json()
    m2 = (
        await client.post(
            f"/api/v1/patients/{test_patient.patient_id}/messages",
            json={"body": "N" * 200, "idempotency_key": "cds-msg-2"},
            headers=auth_headers,
        )
    ).json()

    for m, mrs in [(m1, ("42", "43")), (m2, ("42", "44"))]:
        uid = m["message_uid"]
        tok = (
            await client.post(
                f"/api/v1/devices/{device.device_id}/messages/{uid}/acknowledge",
                headers=dev_headers,
            )
        ).json()["lease_token"]
        r = await client.post(
            f"/api/v1/devices/{device.device_id}/messages/{uid}/status",
            json={
                "status": "NETWORK_ACCEPTED",
                "lease_token": tok,
                "segments": [
                    {"segment_index": 1, "state": "NETWORK_ACCEPTED", "sms_reference": mrs[0]},
                    {"segment_index": 2, "state": "NETWORK_ACCEPTED", "sms_reference": mrs[1]},
                ],
            },
            headers=dev_headers,
        )
        assert r.status_code == 200

    now_iso = datetime.now(timezone.utc).isoformat()

    # Wrong recipient phone must NOT match MR=43 even with valid message_uid hint!
    wrong_recip = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/delivery-report",
        json={
            "sms_reference": "43",
            "recipient_phone": "+8801999999999",
            "cds_status_code": 0,
            "cds_timestamp": now_iso,
            "matched_message_uid": m1["message_uid"],
            "matched_segment_index": 2,
        },
        headers=dev_headers,
    )
    assert wrong_recip.status_code == 200
    assert wrong_recip.json()["matched"] is False

    # Stale pre-submission timestamp must NOT match MR=43
    old_ts = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    stale_ts = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/delivery-report",
        json={
            "sms_reference": "43",
            "recipient_phone": "+8801712345678",
            "cds_status_code": 0,
            "cds_timestamp": old_ts,
        },
        headers=dev_headers,
    )
    assert stale_ts.status_code == 200
    assert stale_ts.json()["matched"] is False

    # MR=42 collides across m1#1 and m2#1 for same device + recipient -> AMBIGUOUS!
    # Even if ESP32 supplies matched_message_uid hint, backend refuses to guess and leaves BOTH unconfirmed!
    amb = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/delivery-report",
        json={
            "sms_reference": "42",
            "recipient_phone": "+8801712345678",
            "cds_status_code": 0,
            "cds_timestamp": now_iso,
            "matched_message_uid": m2["message_uid"],
            "matched_segment_index": 1,
        },
        headers=dev_headers,
    )
    assert amb.status_code == 200
    amb_data = amb.json()
    assert amb_data["matched"] is False
    assert amb_data["ambiguous"] is True
    assert amb_data["candidate_count"] == 2
    assert amb_data["delivery_confirmed"] is False

    # Unique MR=43 matches m1#2 -> partial delivery (1/2 delivered, stays NETWORK_ACCEPTED!)
    # Notice wrong hint uid=m2 is ignored while independent verification succeeds for m1#2!
    ok_part = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/delivery-report",
        json={
            "sms_reference": "43",
            "recipient_phone": "01712345678",
            "cds_status_code": 0,
            "cds_timestamp": now_iso,
            "matched_message_uid": m2["message_uid"],
        },
        headers=dev_headers,
    )
    assert ok_part.status_code == 200
    op = ok_part.json()
    assert op["matched"] is True
    assert op["message_uid"] == m1["message_uid"]
    assert op["segment_index"] == 2
    assert op["segments_delivered"] == 1
    assert op["delivery_status"] == "NETWORK_ACCEPTED"
    assert op["delivery_confirmed"] is False

    # Permanent +CDS failure TP-ST=0x46 on m2#2 -> m2 transitions FAILED while m2#1 stays accepted
    perm_fail = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/delivery-report",
        json={
            "sms_reference": "44",
            "recipient_phone": "+8801712345678",
            "cds_status_code": 0x46,
            "cds_timestamp": now_iso,
        },
        headers=dev_headers,
    )
    assert perm_fail.status_code == 200
    pf = perm_fail.json()
    assert pf["matched"] is True
    assert pf["segment_state"] == "FAILED"
    assert pf["delivery_status"] == "FAILED"


# ---------------------------------------------------------------------------
# 4. Segment-Aware Retry Preserves Concat Ref & Locks Accepted Parts; Uncertain Confirmation
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_partial_retry_locks_accepted_segments_and_requires_uncertain_confirm(
    client: AsyncClient, auth_headers, db_session: AsyncSession, test_patient, test_device
):
    device, api_key = test_device
    await _setup_phones(db_session, test_patient, device)
    dev_headers = {"X-Device-API-Key": api_key}

    # 3-part GSM-7 message
    msg = (
        await client.post(
            f"/api/v1/patients/{test_patient.patient_id}/messages",
            json={"body": "R" * 340, "idempotency_key": "retry-partial-1"},
            headers=auth_headers,
        )
    ).json()
    uid = msg["message_uid"]
    orig_cref = msg["concat_ref"]
    assert msg["total_segments"] == 3

    tok = (
        await client.post(
            f"/api/v1/devices/{device.device_id}/messages/{uid}/acknowledge",
            headers=dev_headers,
        )
    ).json()["lease_token"]

    # Segment 1 accepted (mr=51), Segment 2 FAILED (CMS_500), Segment 3 UNSENT -> overall FAILED
    await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid}/status",
        json={
            "status": "FAILED",
            "lease_token": tok,
            "error_code": "CMS_500",
            "error_message": "Part 2 failed after part 1 accepted.",
            "segments": [
                {"segment_index": 1, "state": "NETWORK_ACCEPTED", "sms_reference": "51"},
                {"segment_index": 2, "state": "FAILED", "error_code": "CMS_500"},
            ],
        },
        headers=dev_headers,
    )

    # Doctor retry sets PARTIAL_RETRY (never resets to 0/N PENDING, preserves concat_ref & seg 1!)
    ret = await client.post(f"/api/v1/messages/{uid}/retry", headers=auth_headers)
    assert ret.status_code == 200
    r_data = ret.json()
    assert r_data["status"] == "PARTIAL_RETRY"
    assert r_data["concat_ref"] == orig_cref
    assert r_data["segments_accepted"] == 1
    assert r_data["has_partial_transmission"] is True
    assert r_data["retry_eligible_segments"] == [2, 3]
    seg1 = next(s for s in r_data["segments"] if s["segment_index"] == 1)
    assert seg1["state"] == "NETWORK_ACCEPTED" and seg1["sms_reference"] == "51"

    # Device /pending returns PARTIAL_RETRY with retry_segment_indices=[2, 3]
    pend = (
        await client.get(
            f"/api/v1/devices/{device.device_id}/messages/pending",
            headers=dev_headers,
        )
    ).json()
    assert pend["count"] == 1
    assert pend["messages"][0]["status"] == "PARTIAL_RETRY"
    assert pend["messages"][0]["retry_segment_indices"] == [2, 3]
    assert pend["messages"][0]["concat_ref"] == orig_cref

    # Ack PARTIAL_RETRY -> QUEUED -> Seg 2 DELIVERY_UNCERTAIN -> overall DELIVERY_UNCERTAIN
    tok2 = (
        await client.post(
            f"/api/v1/devices/{device.device_id}/messages/{uid}/acknowledge",
            headers=dev_headers,
        )
    ).json()["lease_token"]
    unc_r = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid}/status",
        json={
            "status": "DELIVERY_UNCERTAIN",
            "lease_token": tok2,
            "segment_update": {"segment_index": 2, "state": "DELIVERY_UNCERTAIN"},
        },
        headers=dev_headers,
    )
    assert unc_r.status_code == 200
    assert unc_r.json()["delivery_status"] == "DELIVERY_UNCERTAIN"

    # Multipart retry with DELIVERY_UNCERTAIN segment MUST reject 409 without confirmation
    blocked = await client.post(f"/api/v1/messages/{uid}/retry", headers=auth_headers)
    assert blocked.status_code == 409

    blocked_false = await client.post(
        f"/api/v1/messages/{uid}/retry",
        json={"confirm_uncertain_resend": False},
        headers=auth_headers,
    )
    assert blocked_false.status_code == 409

    # Explicit confirmation resets [2, 3] while still keeping seg 1 locked!
    confirmed = await client.post(
        f"/api/v1/messages/{uid}/retry",
        json={"confirm_uncertain_resend": True},
        headers=auth_headers,
    )
    assert confirmed.status_code == 200
    c_data = confirmed.json()
    assert c_data["status"] == "PARTIAL_RETRY"
    assert c_data["retry_eligible_segments"] == [2, 3]
    assert c_data["uncertain_segments"] == []
    assert c_data["segments_accepted"] == 1


# ---------------------------------------------------------------------------
# 5. Alembic Revision 003 Upgrade / Downgrade / Upgrade & Legacy Preservation
# ---------------------------------------------------------------------------
def test_alembic_003_sqlite_roundtrip_and_migrate_006(tmp_path: Path, monkeypatch):
    from app.core.config import settings

    db_file = tmp_path / "alembic_003_test.db"
    sqlite_url = f"sqlite+aiosqlite:///{db_file}"
    monkeypatch.setattr(settings, "DATABASE_URL", sqlite_url)

    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(REPO_ROOT / "backend" / "alembic"))
    cfg.set_main_option("sqlalchemy.url", sqlite_url)

    # Upgrade to 002, insert legacy single-part historical row, upgrade to 003
    command.upgrade(cfg, "002_patient_sms_messaging")
    with sqlite3.connect(db_file) as conn:
        conn.execute("INSERT INTO patients (patient_id, full_name, is_archived) VALUES ('P_LEG', 'Legacy P', 0)")
        conn.execute(
            "INSERT INTO patient_messages (message_uid, patient_id, direction, body, status, sms_reference, delivery_confirmed, device_acknowledged, retry_count) "
            "VALUES ('msg_legacy_001', 1, 'OUTGOING', 'Legacy message', 'DELIVERED', '77', 1, 1, 0)"
        )
        conn.commit()

    command.upgrade(cfg, "003_multipart_sms_segments")
    with sqlite3.connect(db_file) as conn:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(patient_messages)")}
        assert {"sms_encoding", "concat_ref", "total_segments", "segments_accepted", "segments_delivered"} <= cols
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert "patient_message_segments" in tables
        row = conn.execute(
            "SELECT message_uid, body, status, sms_reference, total_segments FROM patient_messages WHERE message_uid='msg_legacy_001'"
        ).fetchone()
        assert row == ("msg_legacy_001", "Legacy message", "DELIVERED", "77", 1)

    # Downgrade -> 002 -> Upgrade -> 003 preserves legacy row!
    command.downgrade(cfg, "002_patient_sms_messaging")
    with sqlite3.connect(db_file) as conn:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert "patient_message_segments" not in tables

    command.upgrade(cfg, "003_multipart_sms_segments")
    with sqlite3.connect(db_file) as conn:
        row2 = conn.execute(
            "SELECT message_uid, status FROM patient_messages WHERE message_uid='msg_legacy_001'"
        ).fetchone()
        assert row2 == ("msg_legacy_001", "DELIVERED")

    # Verify standalone migrate.py (001..006)
    legacy_sqlite = tmp_path / "standalone_migrate_006.db"
    run_migrations(legacy_sqlite)
    with sqlite3.connect(legacy_sqlite) as conn:
        migrate_006_multipart_sms_segments(conn)
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert "patient_message_segments" in tables


# ---------------------------------------------------------------------------
# 6. Doctor UI Status Rendering & Composer Parity Check
# ---------------------------------------------------------------------------
def test_frontend_multipart_ui_and_partial_retry_status_coverage():
    page_src = FRONTEND_COMM_PAGE.read_text(encoding="utf-8")
    types_src = FRONTEND_TYPES.read_text(encoding="utf-8")

    assert "'PARTIAL_RETRY'" in types_src
    assert "MessageSegment" in types_src
    assert "case 'PARTIAL_RETRY':" in page_src
    assert "analyzeSmsComposer" in page_src
    assert "confirm_uncertain_resend: true" in page_src
    assert "Retry Remaining Parts" in page_src
    assert "Retry (0 Sent)" in page_src


# ---------------------------------------------------------------------------
# 7. 8-bit TP-MR Reuse Across Recipients, Devices, Closed/Aged Dispatches & Retries
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_tp_mr_reuse_across_recipients_devices_dispatches_and_retry(
    client: AsyncClient, auth_headers, db_session: AsyncSession, test_patient, test_device
):
    from app.security.device_auth import generate_device_api_key, hash_device_api_key

    device1, key1 = test_device
    await _setup_phones(db_session, test_patient, device1)
    h1 = {"X-Device-API-Key": key1}

    # Create a second patient + device so we verify isolation across both recipients & devices
    p2 = Patient(patient_id="P_MR2", full_name="Second Patient", phone_number="+8801811112222")
    db_session.add(p2)
    await db_session.flush()
    full_k2, kid2, pref2, sec2 = generate_device_api_key()
    device2 = Device(
        device_id="ESP32-MR-002",
        patient_id=p2.id,
        sim_phone_number="+8801911112222",
        api_key_id=kid2,
        api_key_prefix=pref2,
        api_key_hash=hash_device_api_key(sec2),
        is_active=True,
    )
    db_session.add(device2)
    await db_session.commit()
    h2 = {"X-Device-API-Key": full_k2}

    async def _queue_and_accept_with_mr(patient_code: str, dev_id: str, dev_h: dict, body: str, mr: str, key: str):
        r = await client.post(
            f"/api/v1/patients/{patient_code}/messages",
            json={"body": body, "idempotency_key": key},
            headers=auth_headers,
        )
        assert r.status_code == 201
        uid = r.json()["message_uid"]
        tok = (
            await client.post(
                f"/api/v1/devices/{dev_id}/messages/{uid}/acknowledge",
                headers=dev_h,
            )
        ).json()["lease_token"]
        st = await client.post(
            f"/api/v1/devices/{dev_id}/messages/{uid}/status",
            json={
                "status": "NETWORK_ACCEPTED",
                "lease_token": tok,
                "sms_reference": mr,
                "segment_update": {
                    "segment_index": 1,
                    "state": "NETWORK_ACCEPTED",
                    "sms_reference": mr,
                },
            },
            headers=dev_h,
        )
        assert st.status_code == 200
        return uid, tok

    now_iso = datetime.now(timezone.utc).isoformat()

    # Case A: Same device sends to different recipient override phone (+8801799998888) sharing MR=42
    uid_rec_a, _ = await _queue_and_accept_with_mr(
        test_patient.patient_id, device1.device_id, h1, "Dispatch A", "42", "mr-diff-rec-a"
    )
    r_b = await client.post(
        f"/api/v1/patients/{test_patient.patient_id}/messages",
        json={
            "body": "Dispatch B other recipient",
            "recipient_phone": "+8801799998888",
            "idempotency_key": "mr-diff-rec-b",
        },
        headers=auth_headers,
    )
    assert r_b.status_code == 201
    uid_rec_b = r_b.json()["message_uid"]
    tok_b = (
        await client.post(
            f"/api/v1/devices/{device1.device_id}/messages/{uid_rec_b}/acknowledge",
            headers=h1,
        )
    ).json()["lease_token"]
    assert (
        await client.post(
            f"/api/v1/devices/{device1.device_id}/messages/{uid_rec_b}/status",
            json={
                "status": "NETWORK_ACCEPTED",
                "lease_token": tok_b,
                "sms_reference": "42",
                "segment_update": {"segment_index": 1, "state": "NETWORK_ACCEPTED", "sms_reference": "42"},
            },
            headers=h1,
        )
    ).status_code == 200

    # Case B: Second device ALSO uses MR=42 concurrently
    uid_dev2, _ = await _queue_and_accept_with_mr(
        p2.patient_id, device2.device_id, h2, "Device 2 MR42", "42", "mr-diff-dev2"
    )

    # +CDS for device1 + recipient A resolves ONLY uid_rec_a cleanly
    cds_a = await client.post(
        f"/api/v1/devices/{device1.device_id}/messages/delivery-report",
        json={
            "sms_reference": "42",
            "recipient_phone": test_patient.phone_number,
            "cds_status_code": 0,
            "cds_timestamp": now_iso,
        },
        headers=h1,
    )
    assert cds_a.status_code == 200
    assert cds_a.json()["matched"] is True
    assert cds_a.json()["ambiguous"] is False
    assert cds_a.json()["message_uid"] == uid_rec_a

    # +CDS for device1 + recipient B resolves ONLY uid_rec_b cleanly
    cds_b = await client.post(
        f"/api/v1/devices/{device1.device_id}/messages/delivery-report",
        json={
            "sms_reference": "42",
            "recipient_phone": "+8801799998888",
            "cds_status_code": 0,
            "cds_timestamp": now_iso,
        },
        headers=h1,
    )
    assert cds_b.status_code == 200
    assert cds_b.json()["matched"] is True
    assert cds_b.json()["message_uid"] == uid_rec_b

    # +CDS for device2 + p2 resolves ONLY uid_dev2 cleanly
    cds_d2 = await client.post(
        f"/api/v1/devices/{device2.device_id}/messages/delivery-report",
        json={
            "sms_reference": "42",
            "recipient_phone": p2.phone_number,
            "cds_status_code": 0,
            "cds_timestamp": now_iso,
        },
        headers=h2,
    )
    assert cds_d2.status_code == 200
    assert cds_d2.json()["matched"] is True
    assert cds_d2.json()["message_uid"] == uid_dev2

    # Case C: Same device + same recipient sequentially reuses MR=42 after uid_rec_a is closed DELIVERED -> succeeds!
    uid_seq, _ = await _queue_and_accept_with_mr(
        test_patient.patient_id, device1.device_id, h1, "Subsequent wraparound MR42", "42", "mr-wrap-1"
    )
    # Report permanent +CDS failure (0x46) on uid_seq, then Doctor Retry -> new dispatch gets MR=45 without 409!
    fail_cds = await client.post(
        f"/api/v1/devices/{device1.device_id}/messages/delivery-report",
        json={
            "sms_reference": "42",
            "recipient_phone": test_patient.phone_number,
            "cds_status_code": 0x46,
            "cds_timestamp": now_iso,
        },
        headers=h1,
    )
    assert fail_cds.status_code == 200
    assert fail_cds.json()["matched"] is True
    assert fail_cds.json()["delivery_status"] == "FAILED"

    ret = await client.post(f"/api/v1/messages/{uid_seq}/retry", headers=auth_headers)
    assert ret.status_code == 200
    assert ret.json()["status"] == "PENDING"
    assert ret.json()["segments"][0]["sms_reference"] is None

    tok_retry = (
        await client.post(
            f"/api/v1/devices/{device1.device_id}/messages/{uid_seq}/acknowledge",
            headers=h1,
        )
    ).json()["lease_token"]
    acc_new_mr = await client.post(
        f"/api/v1/devices/{device1.device_id}/messages/{uid_seq}/status",
        json={
            "status": "NETWORK_ACCEPTED",
            "lease_token": tok_retry,
            "sms_reference": "45",
            "segment_update": {"segment_index": 1, "state": "NETWORK_ACCEPTED", "sms_reference": "45"},
        },
        headers=h1,
    )
    assert acc_new_mr.status_code == 200
    assert acc_new_mr.json()["sms_reference"] == "45"

    # Case D: Aged unconfirmed open segment (> 7 days old) with MR=90 does not block a fresh dispatch reusing MR=90
    uid_old, _ = await _queue_and_accept_with_mr(
        test_patient.patient_id, device1.device_id, h1, "Aged unconfirmed", "90", "mr-aged-1"
    )
    old_row = (
        await db_session.execute(
            select(MessageSegment)
            .join(PatientMessage, MessageSegment.message_id == PatientMessage.id)
            .where(PatientMessage.message_uid == uid_old)
        )
    ).scalar_one()
    old_row.accepted_at = datetime.now(timezone.utc) - timedelta(days=9)
    old_row.submitted_at = datetime.now(timezone.utc) - timedelta(days=9)
    await db_session.commit()

    uid_fresh, _ = await _queue_and_accept_with_mr(
        test_patient.patient_id, device1.device_id, h1, "Fresh MR90", "90", "mr-fresh-1"
    )
    cds_fresh = await client.post(
        f"/api/v1/devices/{device1.device_id}/messages/delivery-report",
        json={
            "sms_reference": "90",
            "recipient_phone": test_patient.phone_number,
            "cds_status_code": 0,
            "cds_timestamp": now_iso,
        },
        headers=h1,
    )
    assert cds_fresh.status_code == 200
    assert cds_fresh.json()["matched"] is True
    assert cds_fresh.json()["ambiguous"] is False
    assert cds_fresh.json()["message_uid"] == uid_fresh


# ---------------------------------------------------------------------------
# 8. Incoming Multi-Part Patient SMS Reassembly (Out-of-Order & Idempotent)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_incoming_multipart_sms_reassembly_out_of_order_and_idempotency(
    client: AsyncClient, auth_headers, db_session: AsyncSession, test_patient, test_device
):
    device, api_key = test_device
    await _setup_phones(db_session, test_patient, device)
    dev_headers = {"X-Device-API-Key": api_key}
    base_ts = datetime.now(timezone.utc)

    # Send 3 segments out of order: 2/3 -> (duplicate retry 2/3) -> 3/3 -> 1/3
    p2_payload = {
        "external_message_id": "IN-ESP32-001-MP42-S2",
        "patient_id": test_patient.patient_id,
        "sender_phone": "01712345678",
        "body": "ol 500mg ",
        "received_at": (base_ts + timedelta(seconds=1)).isoformat(),
        "multipart_ref": "CREF-42-2/3",
        "sms_reference": "SIM_SLOT_2",
    }
    r_p2 = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/incoming",
        json=p2_payload,
        headers=dev_headers,
    )
    assert r_p2.status_code == 200
    d_p2 = r_p2.json()
    assert d_p2["status"] == "received"
    assert d_p2["accepted"] is True
    assert d_p2["is_duplicate"] is False
    assert d_p2["total_segments"] == 3
    assert d_p2["segments_received"] == 1
    assert d_p2["reassembly_complete"] is False
    uid_1 = d_p2["message_uid"]

    # Idempotent retry of segment 2/3 MUST be suppressed without altering the parent
    r_p2_dup = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/incoming",
        json=p2_payload,
        headers=dev_headers,
    )
    assert r_p2_dup.status_code == 200
    assert r_p2_dup.json()["status"] == "duplicate"
    assert r_p2_dup.json()["accepted"] is False
    assert r_p2_dup.json()["is_duplicate"] is True
    assert r_p2_dup.json()["message_uid"] == uid_1

    # Segment 3/3 arrives next
    r_p3 = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/incoming",
        json={
            "external_message_id": "IN-ESP32-001-MP42-S3",
            "patient_id": test_patient.patient_id,
            "sender_phone": "+8801712345678",
            "body": "gave me mild nausea.",
            "received_at": (base_ts + timedelta(seconds=2)).isoformat(),
            "multipart_ref": "CREF-42-3/3",
            "sms_reference": "SIM_SLOT_3",
        },
        headers=dev_headers,
    )
    assert r_p3.status_code == 200
    d_p3 = r_p3.json()
    assert d_p3["status"] == "received"
    assert d_p3["message_uid"] == uid_1
    assert d_p3["segments_received"] == 2
    assert d_p3["reassembly_complete"] is False

    # Doctor views partial message and marks it reviewed before late segment 1 arrives
    rev_partial = await client.post(f"/api/v1/messages/{uid_1}/review", headers=auth_headers)
    assert rev_partial.status_code == 200
    assert rev_partial.json()["status"] == "READ_BY_DOCTOR"

    # Segment 1/3 arrives last -> completes exact 1..3 reassembly & re-flags RECEIVED
    r_p1 = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/incoming",
        json={
            "external_message_id": "IN-ESP32-001-MP42-S1",
            "patient_id": test_patient.patient_id,
            "sender_phone": "+8801712345678",
            "body": "Paracetam",
            "received_at": base_ts.isoformat(),
            "multipart_ref": "CREF-42-1/3",
            "sms_reference": "SIM_SLOT_1",
        },
        headers=dev_headers,
    )
    assert r_p1.status_code == 200
    d_p1 = r_p1.json()
    assert d_p1["status"] == "received"
    assert d_p1["message_uid"] == uid_1
    assert d_p1["segments_received"] == 3
    assert d_p1["reassembly_complete"] is True

    # Retry of merged non-primary segment 3/3 MUST also detect duplicate cleanly
    r_p3_dup = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/incoming",
        json={
            "external_message_id": "IN-ESP32-001-MP42-S3",
            "patient_id": test_patient.patient_id,
            "sender_phone": "+8801712345678",
            "body": "gave me mild nausea.",
            "received_at": (base_ts + timedelta(seconds=2)).isoformat(),
            "multipart_ref": "CREF-42-3/3",
            "sms_reference": "SIM_SLOT_3",
        },
        headers=dev_headers,
    )
    assert r_p3_dup.status_code == 200
    assert r_p3_dup.json()["status"] == "duplicate"
    assert r_p3_dup.json()["is_duplicate"] is True
    assert r_p3_dup.json()["message_uid"] == uid_1

    # Verify doctor inbox contains ONE merged, ordered message
    hist = (
        await client.get(
            f"/api/v1/patients/{test_patient.patient_id}/messages",
            headers=auth_headers,
        )
    ).json()
    assert hist["total"] == 1
    assert hist["unread_count"] == 1
    msg = hist["items"][0]
    assert msg["message_uid"] == uid_1
    assert msg["body"] == "Paracetamol 500mg gave me mild nausea."
    assert msg["status"] == "RECEIVED"
    assert msg["concat_ref"] == 42
    assert msg["total_segments"] == 3
    assert msg["segments_delivered"] == 3

    # Distinct 2nd multipart SMS reusing CREF-42 with new external_message_id must NOT overwrite first
    r_b1 = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/incoming",
        json={
            "external_message_id": "IN-ESP32-001-MP42-SECOND-1",
            "sender_phone": "+8801712345678",
            "body": "Second ",
            "received_at": (base_ts + timedelta(minutes=5)).isoformat(),
            "multipart_ref": "CREF-42-1/2",
        },
        headers=dev_headers,
    )
    r_b2 = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/incoming",
        json={
            "external_message_id": "IN-ESP32-001-MP42-SECOND-2",
            "sender_phone": "+8801712345678",
            "body": "message.",
            "received_at": (base_ts + timedelta(minutes=5, seconds=1)).isoformat(),
            "multipart_ref": "CREF-42-2/2",
        },
        headers=dev_headers,
    )
    assert r_b1.status_code == 200 and r_b2.status_code == 200
    assert r_b1.json()["message_uid"] == r_b2.json()["message_uid"] != uid_1
    assert r_b2.json()["reassembly_complete"] is True

    # Single-part SMS continues working with zero regressions
    r_single = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/incoming",
        json={
            "external_message_id": "IN-ESP32-001-SINGLE-99",
            "sender_phone": "+8801712345678",
            "body": "  Feeling much better now.  ",
            "received_at": (base_ts + timedelta(minutes=6)).isoformat(),
        },
        headers=dev_headers,
    )
    assert r_single.status_code == 200
    assert r_single.json()["total_segments"] == 1

    hist2 = (
        await client.get(
            f"/api/v1/patients/{test_patient.patient_id}/messages",
            headers=auth_headers,
        )
    ).json()
    assert hist2["total"] == 3
    bodies = {m["message_uid"]: m["body"] for m in hist2["items"]}
    assert bodies[uid_1] == "Paracetamol 500mg gave me mild nausea."
    assert bodies[r_b2.json()["message_uid"]] == "Second message."
    assert bodies[r_single.json()["message_uid"]] == "Feeling much better now."


def test_alembic_004_incoming_multipart_sqlite_roundtrip(tmp_path: Path, monkeypatch):
    from app.core.config import settings
    from migrations.migrate import migrate_007_incoming_multipart_reassembly

    db_file = tmp_path / "alembic_004_test.db"
    sqlite_url = f"sqlite+aiosqlite:///{db_file}"
    monkeypatch.setattr(settings, "DATABASE_URL", sqlite_url)

    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(REPO_ROOT / "backend" / "alembic"))
    cfg.set_main_option("sqlalchemy.url", sqlite_url)

    command.upgrade(cfg, "004_incoming_multipart_reassembly")
    with sqlite3.connect(db_file) as conn:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(patient_message_segments)")}
        assert {"external_message_id", "segment_body"} <= cols

    command.downgrade(cfg, "003_multipart_sms_segments")
    with sqlite3.connect(db_file) as conn:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(patient_message_segments)")}
        assert "external_message_id" not in cols
        assert "segment_body" not in cols

    command.upgrade(cfg, "004_incoming_multipart_reassembly")
    with sqlite3.connect(db_file) as conn:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(patient_message_segments)")}
        assert {"external_message_id", "segment_body"} <= cols

    # Standalone migrate.py 001..007
    standalone_db = tmp_path / "standalone_007.db"
    run_migrations(standalone_db)
    with sqlite3.connect(standalone_db) as conn:
        migrate_007_incoming_multipart_reassembly(conn)
        cols2 = {row[1] for row in conn.execute("PRAGMA table_info(patient_message_segments)")}
        assert {"external_message_id", "segment_body"} <= cols2
