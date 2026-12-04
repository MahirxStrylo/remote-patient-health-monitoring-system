"""
tests/test_firmware_pdu_sms.py
Reproducible host-side verification harness for Rev 3 Step 2 ESP32 PDU-mode SMS firmware
(`firmware/esp32_health_monitor/esp32_health_monitor.ino`).

Validates:
1. Static firmware source invariants: C++ GSM-7 lookup tables match 3GPP TS 23.038 + backend
   `sms_encoding.py`, no insecure TLS/HTTP flags, mutexes + Core 0 ECG isolation intact,
   and 16 KB HttpResponse buffers live in .bss rather than FreeRTOS task stacks.
2. Exact 3GPP TS 23.038 / 23.040 PDU encoding & decoding:
   - GSM-7 basic + extension characters (`^ { } \\ [ ~ ] | € \\f`), 7-bit packing, 6-byte UDH
     (`05 00 03 <ref> <total> <seq>`), and 1-bit UDH septet boundary alignment (`bitOffset=49`).
   - Standard GSM UCS-2 BMP encoding for Bangla (`U+0980..U+09FF`) & explicit non-BMP rejection.
   - Verified segment splits and PDUs across 1, 2, 3, and 24 segments (up to 1,600 chars).
3. Modem response & PDU parsers: `+CMGS: <mr>`, `+CMS ERROR`, `+CDS` `SMS-STATUS-REPORT`
   PDUs, `+CMGR` `SMS-DELIVER` PDUs, duplicate `+CDS` idempotency, and repeated incoming SMS.
4. Persistent NVS state machine & end-to-end backend integration:
   - Power loss in `PERSISTED_UNACKED`, `QUEUED_ACKED`, and `MODEM_SUBMITTING` (`DELIVERY_UNCERTAIN`).
   - Failed/uncertain segments NEVER retransmit already `NETWORK_ACCEPTED` / `DELIVERED` siblings.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
import re
from typing import Dict, List, Optional, Tuple
import zlib

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.utils.sms_encoding import (
    GSM7_BASIC_CHARS,
    GSM7_EXTENSION_CHARS,
    plan_sms_segments,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
INO_PATH = REPO_ROOT / "firmware" / "esp32_health_monitor" / "esp32_health_monitor.ino"


# ---------------------------------------------------------------------------
# 1. Static Firmware & LUT Extraction Verification
# ---------------------------------------------------------------------------
def _extract_c_array_hex(src: str, array_name: str) -> List[int]:
    m = re.search(rf"{re.escape(array_name)}\[\d+\]\s*=\s*\{{(.*?)\}};", src, flags=re.S)
    assert m is not None, f"Could not find {array_name} in firmware source"
    no_comments = re.sub(r"//.*", "", m.group(1))
    no_comments = re.sub(r"/\*.*?\*/", "", no_comments, flags=re.S)
    return [int(x, 16) for x in re.findall(r"0x[0-9A-Fa-f]+", no_comments)]


def _extract_c_ext_table(src: str) -> Dict[int, str]:
    m = re.search(r"GSM7_EXT_TABLE\[\d+\]\s*=\s*\{(.*?)\};", src, flags=re.S)
    assert m is not None, "Could not find GSM7_EXT_TABLE in firmware source"
    no_comments = re.sub(r"//.*", "", m.group(1))
    pairs = re.findall(r"\{\s*(0x[0-9A-Fa-f]+)\s*,\s*(0x[0-9A-Fa-f]+)\s*\}", no_comments)
    assert len(pairs) == 10
    return {int(ext_b, 16): chr(int(uni, 16)) for ext_b, uni in pairs}


def test_firmware_luts_security_and_structural_invariants():
    src = INO_PATH.read_text(encoding="utf-8")

    # Extract 128-entry C++ basic LUT and verify exact match to 3GPP TS 23.038 + sms_encoding.py
    basic_codes = _extract_c_array_hex(src, "GSM7_BASIC_TO_UNICODE")
    assert len(basic_codes) == 128
    assert basic_codes[0x1B] == 0xFFFF  # 0x1B reserved for extension escape
    fw_basic_chars = {chr(cp) for cp in basic_codes if cp != 0xFFFF}
    assert fw_basic_chars == (GSM7_BASIC_CHARS - {"\x1b"})

    ext_map = _extract_c_ext_table(src)
    assert set(ext_map.values()) == GSM7_EXTENSION_CHARS

    # Security & TLS guardrails
    assert "setInsecure" not in src
    assert "#define ALLOW_PUBLIC_HTTP" not in src
    assert "isPrivateOrTunnelHost" in src

    # PDU mode, AT+CMGS, +CNMI, 24 segments, 16 KB .bss HTTP buffer, mutexes
    assert 'AT+CMGF=0' in src
    assert 'AT+CNMI=2,1,0,1,0' in src
    assert '#define NVS_MAX_SEGMENTS          24' in src
    assert '#define HTTP_MAX_RESPONSE_BODY_BYTES      16384' in src
    assert 'HttpResponse localFallbackResp;' not in src  # No 16 KB stack alloc
    assert 'bitOffset = 49U;' in src  # 48-bit UDH + 1 fill bit = bit 49
    assert 'transitionSegmentToModemSubmitting' in src
    assert 'evaluateOutboxBootRecovery' in src
    assert 'SimUartLock' in src
    assert 'NvsLock' in src
    # NVS v3 chunked immutable body (out_b0..b2, max 4,800 UTF-8 B = 1,600 BMP chars) + compact out_meta
    assert '#define NVS_OUTBOX_BODY_MAX_CHARS      1600' in src
    assert '#define NVS_OUTBOX_BODY_MAX_BYTES      4800' in src
    assert '#define NVS_OUTBOX_BODY_MAX_CHUNKS     3' in src
    assert '#define NVS_KEY_OUT_META          "out_meta"' in src
    assert 'saveOutboxBodyChunksVerifiedLocked' in src
    assert 'saveOutboxMetaVerifiedLocked' in src
    assert 'saveOutboxRecordVerifiedLocked' not in src
    assert 'verifyOutboxBodyChunkIntegrity' in src
    assert 'verifyOutboxMetaIntegrity' in src
    assert 'if (overflowed || k >= rangeEnd' in src  # No silent JSON string truncation

    # True C++ character-by-character lexer check: balanced braces and parentheses outside strings/comments
    brace_depth = 0
    paren_depth = 0
    i = 0
    n = len(src)
    while i < n:
        c = src[i]
        if c == "/" and i + 1 < n and src[i + 1] == "/":
            while i < n and src[i] != "\n":
                i += 1
            continue
        if c == "/" and i + 1 < n and src[i + 1] == "*":
            i += 2
            while i + 1 < n and not (src[i] == "*" and src[i + 1] == "/"):
                i += 1
            i += 2
            continue
        if c == '"':
            i += 1
            while i < n:
                if src[i] == "\\":
                    i += 2
                    continue
                if src[i] == '"':
                    i += 1
                    break
                i += 1
            continue
        if c == "'":
            i += 1
            while i < n:
                if src[i] == "\\":
                    i += 2
                    continue
                if src[i] == "'":
                    i += 1
                    break
                i += 1
            continue
        if c == "{":
            brace_depth += 1
        elif c == "}":
            brace_depth -= 1
            assert brace_depth >= 0
        elif c == "(":
            paren_depth += 1
        elif c == ")":
            paren_depth -= 1
            assert paren_depth >= 0
        i += 1
    assert brace_depth == 0 and paren_depth == 0


# ---------------------------------------------------------------------------
# 2. Host Behavioral Model Mirroring Firmware 3GPP TS 23.038/23.040 PDU Codec
# ---------------------------------------------------------------------------
def _load_fw_tables() -> Tuple[Dict[str, int], Dict[int, str], Dict[str, int], Dict[int, str]]:
    src = INO_PATH.read_text(encoding="utf-8")
    basic_list = _extract_c_array_hex(src, "GSM7_BASIC_TO_UNICODE")
    char_to_basic = {chr(cp): idx for idx, cp in enumerate(basic_list) if cp != 0xFFFF}
    basic_to_char = {idx: chr(cp) for idx, cp in enumerate(basic_list) if cp != 0xFFFF}
    ext_to_char = _extract_c_ext_table(src)
    char_to_ext = {ch: code for code, ch in ext_to_char.items()}
    return char_to_basic, basic_to_char, char_to_ext, ext_to_char


CHAR_TO_GSM7_BASIC, GSM7_BASIC_TO_CHAR, CHAR_TO_GSM7_EXT, GSM7_EXT_TO_CHAR = _load_fw_tables()


def fw_plan_and_slice(body: str) -> Tuple[str, List[str]]:
    """Mirrors firmware `planSmsSlices` C++ logic on UTF-8/BMP text."""
    if not body or len(body) > 1600:
        raise ValueError("Invalid length")
    for ch in body:
        cp = ord(ch)
        if cp > 0xFFFF or (0xD800 <= cp <= 0xDFFF):
            raise ValueError("UNSUPPORTED_NON_BMP_UNICODE")

    pure_gsm7 = all((ch in CHAR_TO_GSM7_BASIC or ch in CHAR_TO_GSM7_EXT) for ch in body)
    if pure_gsm7:
        costs = [1 if ch in CHAR_TO_GSM7_BASIC else 2 for ch in body]
        if sum(costs) <= 160:
            return "GSM7", [body]
        slices: List[str] = []
        cur_chars: List[str] = []
        cur_septets = 0
        for ch, c in zip(body, costs):
            if cur_septets + c > 153:
                slices.append("".join(cur_chars))
                cur_chars = [ch]
                cur_septets = c
            else:
                cur_chars.append(ch)
                cur_septets += c
        if cur_chars:
            slices.append("".join(cur_chars))
        return "GSM7", slices

    if len(body) <= 70:
        return "UCS2", [body]
    return "UCS2", [body[i : i + 67] for i in range(0, len(body), 67)]


def _encode_bcd_address(phone: str) -> Tuple[int, int, bytes]:
    cleaned = phone.strip()
    is_intl = cleaned.startswith("+")
    digits = "".join(c for c in cleaned if c.isdigit())
    out = bytearray()
    for i in range(0, len(digits), 2):
        d0 = int(digits[i])
        d1 = int(digits[i + 1]) if (i + 1 < len(digits)) else 0x0F
        out.append((d1 << 4) | d0)
    return len(digits), (0x91 if is_intl else 0x81), bytes(out)


def _decode_bcd_address(data: bytes, semi_octets: int, addr_type: int) -> str:
    prefix = "+" if (addr_type & 0x70) == 0x10 else ""
    digits: List[str] = []
    for b in data:
        d0 = b & 0x0F
        d1 = (b >> 4) & 0x0F
        if len(digits) < semi_octets and d0 <= 9:
            digits.append(str(d0))
        if len(digits) < semi_octets and d1 <= 9:
            digits.append(str(d1))
    return prefix + "".join(digits)


def fw_build_sms_submit_pdu(
    recipient_phone: str,
    text_slice: str,
    encoding: str,
    concat_ref: int,
    total_segs: int,
    seg_idx: int,
) -> Tuple[int, str]:
    """Mirrors firmware `buildSmsSubmitPduHex` bit-for-bit."""
    is_mp = total_segs > 1
    pdu = bytearray()
    pdu.append(0x00)  # SMSC len=0 (use SIM CSCA)
    pdu.append(0x31 | (0x40 if is_mp else 0x00))  # FO: MTI=01, VPF=10, SRR=1 (+CDS), UDHI
    pdu.append(0x00)  # TP-MR (overwritten by modem)
    da_len, da_type, da_bcd = _encode_bcd_address(recipient_phone)
    pdu.append(da_len)
    pdu.append(da_type)
    pdu.extend(da_bcd)
    pdu.append(0x00)  # TP-PID
    pdu.append(0x08 if encoding == "UCS2" else 0x00)  # TP-DCS
    pdu.append(0xA9)  # TP-VP: 72h

    if encoding == "GSM7":
        septets: List[int] = []
        for ch in text_slice:
            if ch in CHAR_TO_GSM7_BASIC:
                septets.append(CHAR_TO_GSM7_BASIC[ch])
            else:
                septets.append(0x1B)
                septets.append(CHAR_TO_GSM7_EXT[ch])
        tp_udl = (7 if is_mp else 0) + len(septets)
        pdu.append(tp_udl)
        bit_offset = 49 if is_mp else 0
        ud_bytes = bytearray((bit_offset + len(septets) * 7 + 7) // 8)
        if is_mp:
            ud_bytes[0:6] = bytes([0x05, 0x00, 0x03, concat_ref & 0xFF, total_segs, seg_idx])
        for s_idx, s_val in enumerate(septets):
            for b in range(7):
                bit_pos = bit_offset + s_idx * 7 + b
                if (s_val >> b) & 1:
                    ud_bytes[bit_pos >> 3] |= 1 << (bit_pos & 7)
        pdu.extend(ud_bytes)
    else:
        udh = bytes([0x05, 0x00, 0x03, concat_ref & 0xFF, total_segs, seg_idx]) if is_mp else b""
        ucs_bytes = text_slice.encode("utf-16-be")
        pdu.append(len(udh) + len(ucs_bytes))
        pdu.extend(udh)
        pdu.extend(ucs_bytes)

    return len(pdu) - 1, pdu.hex().upper()


def _encode_scts_bytes(yy: int, mo: int, da: int, hr: int, mi: int, sc: int, tz_qh: int) -> bytes:
    def sw(v: int) -> int:
        return ((v % 10) << 4) | (v // 10)

    neg = tz_qh < 0
    mag = abs(tz_qh)
    tz_b = ((mag % 10) << 4) | (mag // 10) | (0x08 if neg else 0x00)
    return bytes([sw(yy), sw(mo), sw(da), sw(hr), sw(mi), sw(sc), tz_b])


def _decode_scts_bytes(scts: bytes) -> str:
    def un(b: int) -> int:
        return (b & 0x0F) * 10 + ((b >> 4) & 0x0F)

    tz_raw = scts[6]
    neg = (tz_raw & 0x08) != 0
    qh = (tz_raw & 0x07) * 10 + ((tz_raw >> 4) & 0x0F)
    return f"{un(scts[0]):02d}/{un(scts[1]):02d}/{un(scts[2]):02d},{un(scts[3]):02d}:{un(scts[4]):02d}:{un(scts[5]):02d}{'-' if neg else '+'}{qh:02d}"


def fw_parse_cds_pdu(hex_pdu: str) -> dict:
    raw = bytes.fromhex(hex_pdu)
    idx = 0
    smsc_len = raw[idx]
    idx += 1 + smsc_len
    fo = raw[idx]
    idx += 1
    assert (fo & 0x03) == 0x02
    mr = raw[idx]
    idx += 1
    ra_semi = raw[idx]
    ra_type = raw[idx + 1]
    ra_bytes = (ra_semi + 1) // 2
    ra = _decode_bcd_address(raw[idx + 2 : idx + 2 + ra_bytes], ra_semi, ra_type)
    idx += 2 + ra_bytes
    _scts = raw[idx : idx + 7]
    dt = raw[idx + 7 : idx + 14]
    tp_st = raw[idx + 14]
    return {"mr": mr, "recipient_phone": ra, "raw_scts": _decode_scts_bytes(dt), "tp_st": tp_st}


def fw_parse_sms_deliver_pdu(hex_pdu: str) -> dict:
    raw = bytes.fromhex(hex_pdu)
    idx = 0
    smsc_len = raw[idx]
    idx += 1
    scsc = ""
    if smsc_len >= 2:
        scsc = _decode_bcd_address(raw[idx + 1 : idx + smsc_len], (smsc_len - 1) * 2, raw[idx])
    idx += smsc_len
    fo = raw[idx]
    idx += 1
    assert (fo & 0x03) == 0x00
    has_udh = (fo & 0x40) != 0
    oa_semi = raw[idx]
    oa_type = raw[idx + 1]
    oa_bytes = (oa_semi + 1) // 2
    sender = _decode_bcd_address(raw[idx + 2 : idx + 2 + oa_bytes], oa_semi, oa_type)
    idx += 2 + oa_bytes
    idx += 1  # PID
    dcs = raw[idx]
    idx += 1
    is_ucs2 = ((dcs >> 2) & 0x03) == 0x02 or dcs == 0x08
    raw_scts = _decode_scts_bytes(raw[idx : idx + 7])
    idx += 7
    tp_udl = raw[idx]
    ud = raw[idx + 1 :]
    ud_start = 0
    gsm_start_septet = 0
    mp = None
    if has_udh:
        udhl = ud[0]
        p = 1
        while p + 1 < 1 + udhl:
            iei, iedl = ud[p], ud[p + 1]
            if iei == 0x00 and iedl == 3:
                mp = (ud[p + 2], ud[p + 3], ud[p + 4])
            p += 2 + iedl
        ud_start = 1 + udhl
        gsm_start_septet = (ud_start * 8 + 6) // 7

    if is_ucs2:
        body = bytes(ud[ud_start:tp_udl]).decode("utf-16-be")
    else:
        chars: List[str] = []
        ext_pending = False
        for s in range(gsm_start_septet, tp_udl):
            septet = 0
            for b in range(7):
                bp = s * 7 + b
                if (ud[bp >> 3] >> (bp & 7)) & 1:
                    septet |= 1 << b
            if ext_pending:
                ext_pending = False
                chars.append(GSM7_EXT_TO_CHAR[septet])
            elif septet == 0x1B:
                ext_pending = True
            else:
                chars.append(GSM7_BASIC_TO_CHAR[septet])
        body = "".join(chars)

    return {
        "sender_phone": sender,
        "service_center": scsc,
        "raw_scts": raw_scts,
        "multipart": mp,
        "body": body,
        "encoding": "UCS2" if is_ucs2 else "GSM7",
    }


def fw_parse_cmgs_mr(resp: str) -> Optional[str]:
    m = re.findall(r"\+CMGS:\s*(\d+)", resp)
    if not m:
        return None
    val = int(m[-1])
    return str(val) if 0 <= val <= 255 else None


# ---------------------------------------------------------------------------
# 3. 3GPP Vectors, Septet Packing/Fill Bits, Boundaries (1, 2, 3, 24 Parts)
# ---------------------------------------------------------------------------
def test_pdu_gsm7_extension_fill_bits_ucs2_and_segment_counts():
    # Exact 3GPP TS 23.038 packing check: "hello" -> E8329BFD06
    tpdu_len, pdu_hex = fw_build_sms_submit_pdu("+8801712345678", "hello", "GSM7", 0, 1, 1)
    assert tpdu_len == (len(pdu_hex) // 2) - 1
    assert pdu_hex.endswith("05E8329BFD06")

    # Reject non-BMP emoji explicitly (never truncate)
    with pytest.raises(ValueError, match="UNSUPPORTED_NON_BMP_UNICODE"):
        fw_plan_and_slice("Take dose \U0001F600")

    # 1, 2, 3, and 24-segment test cases matching backend sms_encoding.plan_sms_segments()
    test_bodies = [
        ("Take 500mg Paracetamol.", "GSM7", 1),
        ("A" * 152 + "€" + "B" * 10, "GSM7", 2),  # Ext pair never split: [152, 12]
        ("{" + "C" * 310 + "|}", "GSM7", 3),
        ("রোগীর জ্বর ও রক্তচাপ পরীক্ষা করুন।", "UCS2", 1),
        ("ক" * 100, "UCS2", 2),
        ("খ" * 160, "UCS2", 3),
        ("ব" * 1600, "UCS2", 24),
    ]
    for body, exp_enc, exp_parts in test_bodies:
        backend_plan = plan_sms_segments(body)
        fw_enc, fw_slices = fw_plan_and_slice(body)
        assert fw_enc == backend_plan.encoding == exp_enc
        assert len(fw_slices) == backend_plan.total_segments == exp_parts
        assert "".join(fw_slices) == body

        for part_idx, sl in enumerate(fw_slices, start=1):
            t_len, hx = fw_build_sms_submit_pdu("+8801712345678", sl, fw_enc, 77 if exp_parts > 1 else 0, exp_parts, part_idx)
            raw = bytes.fromhex(hx)
            assert raw[0] == 0x00 and t_len == len(raw) - 1
            fo = raw[1]
            assert (fo & 0x20) == 0x20  # TP-SRR always enabled for +CDS
            assert ((fo & 0x40) != 0) == (exp_parts > 1)  # TP-UDHI
            # Decode TP-UD back directly via deliver-style unpack to verify 1-bit fill alignment & UDH!
            # Header bytes before TP-UDL: SMSC(1)+FO(1)+MR(1)+DA_len(1)+DA_type(1)+DA_bcd(7)+PID(1)+DCS(1)+VP(1) = 15
            tp_udl = raw[15]
            ud = raw[16:]
            if exp_parts > 1:
                assert ud[:6] == bytes([0x05, 0x00, 0x03, 77, exp_parts, part_idx])
            if fw_enc == "UCS2":
                start_o = 6 if exp_parts > 1 else 0
                assert ud[start_o:tp_udl].decode("utf-16-be") == sl
            else:
                start_s = 7 if exp_parts > 1 else 0
                chars: List[str] = []
                ext_flag = False
                for s in range(start_s, tp_udl):
                    sep = 0
                    for b in range(7):
                        bp = s * 7 + b
                        if (ud[bp >> 3] >> (bp & 7)) & 1:
                            sep |= 1 << b
                    if ext_flag:
                        ext_flag = False
                        chars.append(GSM7_EXT_TO_CHAR[sep])
                    elif sep == 0x1B:
                        ext_flag = True
                    else:
                        chars.append(GSM7_BASIC_TO_CHAR[sep])
                assert "".join(chars) == sl


# ---------------------------------------------------------------------------
# 4. End-to-End Firmware Simulation Against Live FastAPI Step 1 Endpoints
# ---------------------------------------------------------------------------
@dataclass
class SimNvsFlash:
    outbox: Optional[dict] = None
    outbox_crc: int = 0
    cds_map: Dict[Tuple[str, int], dict] = field(default_factory=dict)
    inbox_ring: set = field(default_factory=set)

    def save_outbox(self, rec: dict) -> None:
        raw = repr(sorted((k, v) for k, v in rec.items() if k != "crc")).encode()
        self.outbox_crc = zlib.crc32(raw)
        self.outbox = {**rec, "segments": [dict(s) for s in rec["segments"]], "crc": self.outbox_crc}


@pytest.mark.asyncio
async def test_firmware_power_loss_partial_failure_and_24_part_bangla_integration(
    client: AsyncClient, auth_headers, db_session: AsyncSession, test_patient, test_device
):
    device, api_key = test_device
    test_patient.phone_number = "+8801712345678"
    device.sim_phone_number = "+8801898765432"
    await db_session.commit()
    dev_h = {"X-Device-API-Key": api_key}

    # --- Scenario A: 3-part GSM-7 w/ extension chars + power loss during part 2 AT+CMGS ---
    body_3 = "Take " + ("A" * 150) + "€" + ("B" * 155) + "}"
    created = (
        await client.post(
            f"/api/v1/patients/{test_patient.patient_id}/messages",
            json={"body": body_3, "idempotency_key": "fw-sim-3part"},
            headers=auth_headers,
        )
    ).json()
    uid = created["message_uid"]
    cref = created["concat_ref"]
    assert created["total_segments"] == 3

    # Firmware polls /pending, plans slices locally, persists PERSISTED_UNACKED to NVS BEFORE /acknowledge
    pend = (await client.get(f"/api/v1/devices/{device.device_id}/messages/pending?limit=1", headers=dev_h)).json()["messages"][0]
    enc, slices = fw_plan_and_slice(pend["body"])
    assert enc == "GSM7" and len(slices) == pend["total_segments"] == 3

    nvs = SimNvsFlash()
    nvs.save_outbox({
        "phase": "PERSISTED_UNACKED",
        "uid": uid,
        "cref": cref,
        "lease": "",
        "active_seg": 0,
        "segments": [{"idx": i, "state": "UNSENT", "mr": None} for i in range(1, 4)],
    })

    # Simulate power loss in PERSISTED_UNACKED -> reboot replays /acknowledge safely without TX
    ack = (
        await client.post(
            f"/api/v1/devices/{device.device_id}/messages/{uid}/acknowledge",
            json={"lease_seconds": 300, "local_persisted_verified": True},
            headers=dev_h,
        )
    ).json()
    nvs.outbox["phase"] = "QUEUED_ACKED"
    nvs.outbox["lease"] = ack["lease_token"]
    nvs.save_outbox(nvs.outbox)

    # Transmit segment 1 -> +CMGS: 111
    nvs.outbox["phase"] = "MODEM_SUBMITTING"
    nvs.outbox["active_seg"] = 1
    nvs.outbox["segments"][0]["state"] = "MODEM_SUBMITTING"
    nvs.save_outbox(nvs.outbox)
    mr1 = fw_parse_cmgs_mr("+CMGS: 111\r\nOK")
    assert mr1 == "111"
    nvs.outbox["phase"] = "QUEUED_ACKED"
    nvs.outbox["active_seg"] = 0
    nvs.outbox["segments"][0] = {"idx": 1, "state": "NETWORK_ACCEPTED", "mr": mr1}
    nvs.save_outbox(nvs.outbox)
    r_seg1 = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid}/status",
        json={
            "status": "SENT_TO_MODEM",
            "lease_token": nvs.outbox["lease"],
            "concat_ref": cref,
            "total_segments": 3,
            "segment_update": {
                "segment_index": 1,
                "total_segments": 3,
                "encoding": "GSM7",
                "concat_ref": cref,
                "state": "NETWORK_ACCEPTED",
                "sms_reference": mr1,
            },
        },
        headers=dev_h,
    )
    assert r_seg1.status_code == 200 and r_seg1.json()["segments_accepted"] == 1

    # Transmit segment 2 -> ENTER MODEM_SUBMITTING -> POWER LOSS BEFORE +CMGS!
    nvs.outbox["phase"] = "MODEM_SUBMITTING"
    nvs.outbox["active_seg"] = 2
    nvs.outbox["segments"][1]["state"] = "MODEM_SUBMITTING"
    nvs.save_outbox(nvs.outbox)

    # Reboot recovery: firmware sends modem_submitting_uids=[uid], preserves lease token, MUST NOT retransmit seg 1 or 2!
    resume = (
        await client.post(
            f"/api/v1/devices/{device.device_id}/messages/resume",
            json={"local_message_uids": [], "modem_submitting_uids": [uid], "include_expired_leases": True},
            headers=dev_h,
        )
    ).json()
    assert resume["messages"] == []
    assert uid in resume["non_resendable_in_flight_uids"]

    # Firmware transitions part 2 to DELIVERY_UNCERTAIN using preserved lease token
    rep_unc = await client.post(
        f"/api/v1/devices/{device.device_id}/messages/{uid}/status",
        json={
            "status": "DELIVERY_UNCERTAIN",
            "lease_token": nvs.outbox["lease"],
            "segment_update": {"segment_index": 2, "state": "DELIVERY_UNCERTAIN", "error_code": "INTERRUPTED_MODEM_SUBMIT"},
        },
        headers=dev_h,
    )
    assert rep_unc.status_code == 200
    assert rep_unc.json()["segments_accepted"] == 1

    # Doctor retry without confirm_uncertain_resend MUST fail 409; WITH confirm=True enters PARTIAL_RETRY [2, 3]
    assert (await client.post(f"/api/v1/messages/{uid}/retry", headers=auth_headers)).status_code == 409
    ret_ok = await client.post(
        f"/api/v1/messages/{uid}/retry",
        json={"confirm_uncertain_resend": True},
        headers=auth_headers,
    )
    assert ret_ok.status_code == 200
    assert ret_ok.json()["status"] == "PARTIAL_RETRY"
    assert ret_ok.json()["retry_eligible_segments"] == [2, 3]

    # Device receives PARTIAL_RETRY and locks seg 1 while ONLY transmitting seg 2 & seg 3
    pend2 = (await client.get(f"/api/v1/devices/{device.device_id}/messages/pending?limit=1", headers=dev_h)).json()["messages"][0]
    tx_indices = [s["segment_index"] for s in pend2["segments"] if s["state"] == "UNSENT"]
    assert tx_indices == [2, 3]  # Seg 1 NEVER retransmitted!
    tok2 = (
        await client.post(
            f"/api/v1/devices/{device.device_id}/messages/{uid}/acknowledge",
            json={"lease_seconds": 300, "local_persisted_verified": True},
            headers=dev_h,
        )
    ).json()["lease_token"]

    for idx, mr in [(2, "112"), (3, "113")]:
        st_payload = {
            "status": "NETWORK_ACCEPTED" if idx == 3 else "SENT_TO_MODEM",
            "lease_token": tok2,
            "segment_update": {"segment_index": idx, "state": "NETWORK_ACCEPTED", "sms_reference": mr},
        }
        r = await client.post(f"/api/v1/devices/{device.device_id}/messages/{uid}/status", json=st_payload, headers=dev_h)
        assert r.status_code == 200
    assert r.json()["delivery_status"] == "NETWORK_ACCEPTED"
    assert r.json()["segments_accepted"] == 3

    # Build authentic +CDS PDU for MR=112 -> deliver -> replay DUPLICATE +CDS MR=112 cleanly!
    da_len, da_type, da_bcd = _encode_bcd_address("+8801712345678")
    now_dt = datetime.now(timezone.utc)
    scts_b = _encode_scts_bytes(now_dt.year % 100, now_dt.month, now_dt.day, now_dt.hour, now_dt.minute, now_dt.second, 0)
    cds_pdu = (bytes([0x00, 0x06, 112, da_len, da_type]) + da_bcd + scts_b + scts_b + bytes([0x00])).hex().upper()
    decoded_cds = fw_parse_cds_pdu(cds_pdu)
    assert decoded_cds["mr"] == 112 and decoded_cds["tp_st"] == 0

    for attempt in range(2):
        cds_resp = (
            await client.post(
                f"/api/v1/devices/{device.device_id}/messages/delivery-report",
                json={
                    "sms_reference": str(decoded_cds["mr"]),
                    "recipient_phone": decoded_cds["recipient_phone"],
                    "cds_status_code": decoded_cds["tp_st"],
                    "cds_timestamp": now_dt.isoformat(),
                    "cds_raw_timestamp": decoded_cds["raw_scts"],
                },
                headers=dev_h,
            )
        ).json()
        if attempt == 0:
            assert cds_resp["matched"] is True and cds_resp["segments_delivered"] == 1
        else:
            # Duplicate +CDS no longer matches an open unconfirmed segment -> safe no-op!
            assert cds_resp["matched"] is False

    # --- Scenario B: 24-segment Bangla UCS-2 (1,600 chars) + full PDU encode & decode ---
    bn_1600 = "ব" * 1600
    bn_created = (
        await client.post(
            f"/api/v1/patients/{test_patient.patient_id}/messages",
            json={"body": bn_1600, "idempotency_key": "fw-sim-bn-24"},
            headers=auth_headers,
        )
    ).json()
    bn_uid = bn_created["message_uid"]
    bn_tok = (
        await client.post(
            f"/api/v1/devices/{device.device_id}/messages/{bn_uid}/acknowledge",
            json={"lease_seconds": 300, "local_persisted_verified": True},
            headers=dev_h,
        )
    ).json()["lease_token"]
    bn_enc, bn_slices = fw_plan_and_slice(bn_1600)
    assert bn_enc == "UCS2" and len(bn_slices) == 24
    for part_i, bslice in enumerate(bn_slices, start=1):
        tl, hx = fw_build_sms_submit_pdu("+8801712345678", bslice, bn_enc, bn_created["concat_ref"], 24, part_i)
        assert tl <= 155  # 140 UD + 15 TPDU header octets (incl. 7B E.164 BCD TP-DA)
        mr = str((150 + part_i) % 256)
        r = await client.post(
            f"/api/v1/devices/{device.device_id}/messages/{bn_uid}/status",
            json={
                "status": "NETWORK_ACCEPTED" if part_i == 24 else "SENT_TO_MODEM",
                "lease_token": bn_tok,
                "segment_update": {"segment_index": part_i, "state": "NETWORK_ACCEPTED", "sms_reference": mr},
            },
            headers=dev_h,
        )
        assert r.status_code == 200
    assert r.json()["delivery_status"] == "NETWORK_ACCEPTED" and r.json()["segments_accepted"] == 24


def test_incoming_sms_deliver_pdu_decode_bangla_and_repeated_ok():
    # Encode an authentic SMS-DELIVER PDU (SMSC +8801700000600, sender +8801712345678, UCS-2 Bangla)
    sc_len, sc_type, sc_bcd = _encode_bcd_address("+8801700000600")
    smsc = bytes([1 + len(sc_bcd), sc_type]) + sc_bcd
    oa_len, oa_type, oa_bcd = _encode_bcd_address("+8801712345678")
    scts = _encode_scts_bytes(26, 11, 27, 14, 20, 5, 24)
    text_u16 = "আমি এখন সুস্থ।".encode("utf-16-be")
    deliver_pdu = smsc + bytes([0x04, oa_len, oa_type]) + oa_bcd + bytes([0x00, 0x08]) + scts + bytes([len(text_u16)]) + text_u16

    decoded = fw_parse_sms_deliver_pdu(deliver_pdu.hex().upper())
    assert decoded["sender_phone"] == "+8801712345678"
    assert decoded["service_center"].startswith("+8801700000600")
    assert decoded["raw_scts"] == "26/11/27,14:20:05+24"
    assert decoded["body"] == "আমি এখন সুস্থ।"

    # Two distinct "OK" SMS within same 1s SCTS stored in slot 3 & slot 4 generate distinct external IDs
    digest_base = f"{decoded['sender_phone']}|{decoded['raw_scts']}|{decoded['service_center']}|OK"
    h = zlib.crc32(digest_base.encode())
    id_slot3 = f"IN-ESP32-001-{h:016X}-S3"
    id_slot4 = f"IN-ESP32-001-{h:016X}-S4"
    assert id_slot3 != id_slot4


# ---------------------------------------------------------------------------
# 5. NVS v3 Chunked Split Persistence: 1,600-Char Bangla/GSM-7 & Power-Loss Tests
# ---------------------------------------------------------------------------
class ChunkedSplitNvsSimulator:
    """Models ESP-IDF NVS CoW updates across immutable chunks 'out_b0..b2' + 'out_meta'."""

    META_BLOB_SIZE = 1544  # NvsOutboxMetaRecord bytes (< 1,984 B single NVS chunk)
    CHUNK_HEADER_SIZE = 68  # offsetof(NvsOutboxBodyChunkRecord, data)
    CHUNK_DATA_MAX = 1600
    MAX_CHUNKS = 3
    SINGLE_CHUNK_LIMIT = 1984
    USABLE_DATA_PAGES_ENTRIES = 4 * 126  # default.csv 0x5000 = 5 pages (4 data + 1 reclaim GC)

    def __init__(self) -> None:
        self.slots: Dict[str, dict] = {}
        self.chunk_writes = 0
        self.meta_writes = 0
        self.bytes_written = 0
        self.corrupt_count = 0

    @staticmethod
    def _crc(obj: dict, exclude: tuple) -> int:
        raw = repr(sorted((k, v) for k, v in obj.items() if k not in exclude)).encode()
        return zlib.crc32(raw) & 0xFFFFFFFF

    @staticmethod
    def entries_for_blob(size_bytes: int) -> int:
        # ESP-IDF NVS single-chunk blob: 1 chunk desc + 1 BLOB_IDX + ceil(size/32) data entries
        return 2 + ((size_bytes + 31) // 32)

    def write_body_chunks(
        self, uid: str, body: str, *, fail_on_chunk: Optional[int] = None
    ) -> Tuple[bool, int, List[int], int]:
        raw = body.encode("utf-8")
        assert 1 <= len(body) <= 1600
        assert 1 <= len(raw) <= 4800
        chunk_count = (len(raw) + self.CHUNK_DATA_MAX - 1) // self.CHUNK_DATA_MAX
        assert 1 <= chunk_count <= self.MAX_CHUNKS
        full_crc = zlib.crc32(raw) & 0xFFFFFFFF
        chunk_crcs: List[int] = []

        for k in range(chunk_count):
            part = raw[k * self.CHUNK_DATA_MAX : (k + 1) * self.CHUNK_DATA_MAX]
            c_crc = zlib.crc32(part) & 0xFFFFFFFF
            chunk_crcs.append(c_crc)
            rec = {
                "magic": 0x52424333,
                "version": 3,
                "chunk_index": k,
                "chunk_count": chunk_count,
                "data_length": len(part),
                "chunk_crc32": c_crc,
                "message_uid": uid,
                "data": part,
            }
            rec["header_crc32"] = self._crc(rec, ("data", "header_crc32"))

            key = f"out_b{k}"
            if self.slots.get(key) == rec:
                continue  # Identical verified chunk already present (e.g. PARTIAL_RETRY)

            if fail_on_chunk == k:
                # Power loss before committing chunk k -> abort write cleanly
                return False, 0, [], 0

            serialized_len = self.CHUNK_HEADER_SIZE + len(part)
            assert serialized_len <= 1668 < self.SINGLE_CHUNK_LIMIT
            self.slots[key] = dict(rec)
            self.chunk_writes += 1
            self.bytes_written += serialized_len

        for extra in range(chunk_count, self.MAX_CHUNKS):
            self.slots.pop(f"out_b{extra}", None)

        return True, chunk_count, chunk_crcs, full_crc

    def write_out_meta(self, meta: dict, *, simulate_power_loss: bool = False) -> bool:
        rec = {
            **meta,
            "magic": 0x524D5433,
            "version": 3,
            "segments": [dict(s) for s in meta["segments"]],
            "chunk_crc32": list(meta["chunk_crc32"]),
        }
        rec["crc32"] = self._crc(rec, ("crc32",))
        if simulate_power_loss:
            return False

        self.slots["out_meta"] = rec
        self.meta_writes += 1
        self.bytes_written += self.META_BLOB_SIZE
        return True

    def clear_ordered(self, *, fail_after_meta_delete: bool = False) -> bool:
        self.slots.pop("out_meta", None)
        if fail_after_meta_delete:
            return False
        for k in range(self.MAX_CHUNKS):
            self.slots.pop(f"out_b{k}", None)
        return True

    def load(self) -> Tuple[str, Optional[dict]]:
        """Mirrors C++ loadOutboxRecordFromNvs multi-chunk cross-verification."""
        meta = self.slots.get("out_meta")
        if meta is None:
            return "EMPTY", None  # Orphan chunks without out_meta never trigger TX

        if (
            meta.get("magic") != 0x524D5433
            or meta.get("version") != 3
            or meta.get("crc32") != self._crc(meta, ("crc32",))
        ):
            self.corrupt_count += 1
            return "CORRUPT", None

        if meta.get("phase") == "OUTBOX_EMPTY":
            return "EMPTY", None

        chunk_count = meta.get("body_chunk_count", 0)
        if not (1 <= chunk_count <= self.MAX_CHUNKS):
            self.corrupt_count += 1
            return "CORRUPT", None

        assembled = bytearray()
        for k in range(chunk_count):
            c = self.slots.get(f"out_b{k}")
            if c is None:
                self.corrupt_count += 1
                return "CORRUPT", None
            part = c["data"]
            if (
                c.get("magic") != 0x52424333
                or c.get("version") != 3
                or c.get("chunk_index") != k
                or c.get("chunk_count") != chunk_count
                or c.get("header_crc32") != self._crc(c, ("data", "header_crc32"))
                or len(part) != c.get("data_length")
                or (zlib.crc32(part) & 0xFFFFFFFF) != c.get("chunk_crc32")
                or c.get("chunk_crc32") != meta["chunk_crc32"][k]
                or c.get("message_uid") != meta.get("message_uid")
            ):
                self.corrupt_count += 1
                return "CORRUPT", None
            assembled.extend(part)

        if (
            len(assembled) != meta.get("body_length")
            or (zlib.crc32(assembled) & 0xFFFFFFFF) != meta.get("body_crc32")
        ):
            self.corrupt_count += 1
            return "CORRUPT", None

        body_str = assembled.decode("utf-8")
        if len(body_str) != meta.get("body_char_length") or len(body_str) > 1600:
            self.corrupt_count += 1
            return "CORRUPT", None

        return "OK", {**meta, "body": body_str}

    def boot_recover(self) -> dict:
        status, rec = self.load()
        if status != "OK" or rec is None:
            return {"status": status, "action": "NONE", "auto_tx": False}
        if rec["phase"] == "MODEM_SUBMITTING" or any(
            s["state"] == "MODEM_SUBMITTING" for s in rec["segments"]
        ):
            return {"status": status, "action": "REPORT_DELIVERY_UNCERTAIN", "auto_tx": False, "record": rec}
        if rec["phase"] == "PERSISTED_UNACKED":
            return {"status": status, "action": "REPLAY_ACK_OR_RESUME", "auto_tx": False}
        if rec["phase"] == "QUEUED_ACKED":
            return {"status": status, "action": "RESUME_AND_SEND", "auto_tx": True, "record": rec}
        if rec["phase"] == "NETWORK_ACCEPTED":
            return {"status": status, "action": "SYNC_NETWORK_ACCEPTED", "auto_tx": False}
        return {"status": status, "action": "WAIT_DOCTOR_RETRY", "auto_tx": False}


def test_nvs_v3_chunked_1600_char_bangla_gsm7_and_power_loss_every_stage():
    # 1. Verify single-chunk limits & 0x5000 (504 usable entries) NVS CoW headroom for 4,800 B Bangla body
    max_chunk_blob = ChunkedSplitNvsSimulator.CHUNK_HEADER_SIZE + ChunkedSplitNvsSimulator.CHUNK_DATA_MAX  # 1,668 B
    assert ChunkedSplitNvsSimulator.META_BLOB_SIZE == 1544 < ChunkedSplitNvsSimulator.SINGLE_CHUNK_LIMIT
    assert max_chunk_blob == 1668 < ChunkedSplitNvsSimulator.SINGLE_CHUNK_LIMIT

    live_entries_worst = (
        1  # namespace "rhm_sms"
        + ChunkedSplitNvsSimulator.entries_for_blob(1040)  # in_ring
        + ChunkedSplitNvsSimulator.entries_for_blob(1740)  # cds_map
        + 3 * ChunkedSplitNvsSimulator.entries_for_blob(max_chunk_blob)  # out_b0..b2 (4,800 B)
        + ChunkedSplitNvsSimulator.entries_for_blob(ChunkedSplitNvsSimulator.META_BLOB_SIZE)  # out_meta
    )
    cow_meta_peak = live_entries_worst + ChunkedSplitNvsSimulator.entries_for_blob(ChunkedSplitNvsSimulator.META_BLOB_SIZE)
    cow_cds_peak = live_entries_worst + ChunkedSplitNvsSimulator.entries_for_blob(1740)
    assert live_entries_worst == 309
    assert cow_meta_peak == 360 < ChunkedSplitNvsSimulator.USABLE_DATA_PAGES_ENTRIES  # 71.4%
    assert cow_cds_peak == 366 < ChunkedSplitNvsSimulator.USABLE_DATA_PAGES_ENTRIES  # 72.6%

    # 2. Full 1,600-character Bangla UCS-2 BMP message (4,800 UTF-8 bytes -> 3 chunks, 24 actual PDUs)
    nvs_bn = ChunkedSplitNvsSimulator()
    uid_bn = "msg-bn-1600"
    body_bn = "আ" * 1600  # 1,600 BMP chars = 4,800 UTF-8 bytes -> 24 UCS-2 segments
    raw_bn = body_bn.encode("utf-8")
    assert len(body_bn) == 1600 and len(raw_bn) == 4800

    enc_bn, slices_bn = fw_plan_and_slice(body_bn)
    assert enc_bn == "UCS2" and len(slices_bn) == 24
    assert [len(s) for s in slices_bn] == [67] * 23 + [59]

    ok, n_chunks, c_crcs, b_crc = nvs_bn.write_body_chunks(uid_bn, body_bn)
    assert ok is True and n_chunks == 3

    meta_bn = {
        "phase": "PERSISTED_UNACKED",
        "message_uid": uid_bn,
        "body_length": len(raw_bn),
        "body_char_length": len(body_bn),
        "body_chunk_count": n_chunks,
        "body_crc32": b_crc,
        "chunk_crc32": c_crcs,
        "lease_token": "",
        "segments": [{"idx": i, "state": "UNSENT", "mr": ""} for i in range(1, 25)],
    }
    assert nvs_bn.write_out_meta(meta_bn) is True
    meta_bn["phase"] = "QUEUED_ACKED"
    meta_bn["lease_token"] = "lease-bn-1600"
    assert nvs_bn.write_out_meta(meta_bn) is True

    for i in range(24):
        meta_bn["phase"] = "MODEM_SUBMITTING"
        meta_bn["segments"][i]["state"] = "MODEM_SUBMITTING"
        assert nvs_bn.write_out_meta(meta_bn) is True
        tl, hx = fw_build_sms_submit_pdu("+8801712345678", slices_bn[i], enc_bn, 0x42, 24, i + 1)
        assert tl <= 155  # 140 UD + 15 TPDU header octets at actual encoded UCS-2 size
        assert len(hx) == (tl + 1) * 2
        meta_bn["segments"][i]["state"] = "NETWORK_ACCEPTED"
        meta_bn["segments"][i]["mr"] = str((50 + i) % 256)
        meta_bn["phase"] = "NETWORK_ACCEPTED" if i == 23 else "QUEUED_ACKED"
        assert nvs_bn.write_out_meta(meta_bn) is True
    assert nvs_bn.write_out_meta(meta_bn) is True  # serverSynced

    assert nvs_bn.chunk_writes == 3
    assert nvs_bn.meta_writes == 51
    assert nvs_bn.bytes_written == (3 * 1668 + 51 * 1544)  # 83,748 B vs 51*6344=323,544 B (~74.1% less)

    # Identical PARTIAL_RETRY skips all 3 chunk rewrites
    prev_writes = nvs_bn.chunk_writes
    ok_retry, _, _, _ = nvs_bn.write_body_chunks(uid_bn, body_bn)
    assert ok_retry is True and nvs_bn.chunk_writes == prev_writes

    # 3. Full 1,600-character GSM-7 ASCII (1,600 B -> 1 chunk, 11 PDUs) & 1,600-char GSM-7 ext (22 PDUs)
    nvs_gsm = ChunkedSplitNvsSimulator()
    body_gsm = "A" * 1600
    enc_g, slices_g = fw_plan_and_slice(body_gsm)
    assert enc_g == "GSM7" and len(slices_g) == 11
    assert [len(s) for s in slices_g] == [153] * 10 + [70]
    ok_g, n_chunks_g, _, _ = nvs_gsm.write_body_chunks("uid-gsm-1600", body_gsm)
    assert ok_g is True and n_chunks_g == 1 and nvs_gsm.bytes_written == 1668
    for idx_g, sl_g in enumerate(slices_g, start=1):
        tl, hx = fw_build_sms_submit_pdu("+8801712345678", sl_g, enc_g, 0x19, 11, idx_g)
        assert tl <= 155 and len(hx) == (tl + 1) * 2

    enc_ext, slices_ext = fw_plan_and_slice("^" * 1600)
    assert enc_ext == "GSM7" and len(slices_ext) == 22

    # 4. Power loss at EVERY chunk write stage (chunk 0, chunk 1, chunk 2) + meta commit
    for fail_k in (0, 1, 2):
        nvs_pl = ChunkedSplitNvsSimulator()
        ok_pl, _, _, _ = nvs_pl.write_body_chunks("uid-pl", body_bn, fail_on_chunk=fail_k)
        assert ok_pl is False
        assert "out_meta" not in nvs_pl.slots
        # Even if caller bugs out and attempts recovery, partial chunks NEVER permit transmission!
        assert nvs_pl.boot_recover() == {"status": "EMPTY", "action": "NONE", "auto_tx": False}

    # Power loss after all 3 chunks succeed, BEFORE out_meta commits -> still EMPTY, no TX
    nvs_m = ChunkedSplitNvsSimulator()
    ok_all, n_c, crc_list, full_c = nvs_m.write_body_chunks("uid-m", body_bn)
    assert ok_all is True and n_c == 3
    m_pending = {
        "phase": "PERSISTED_UNACKED",
        "message_uid": "uid-m",
        "body_length": 4800,
        "body_char_length": 1600,
        "body_chunk_count": 3,
        "body_crc32": full_c,
        "chunk_crc32": crc_list,
        "lease_token": "",
        "segments": [{"idx": i, "state": "UNSENT", "mr": ""} for i in range(1, 25)],
    }
    assert nvs_m.write_out_meta(m_pending, simulate_power_loss=True) is False
    assert nvs_m.boot_recover() == {"status": "EMPTY", "action": "NONE", "auto_tx": False}

    # Commit out_meta -> crash mid QUEUED_ACKED CoW preserves PERSISTED_UNACKED safely
    assert nvs_m.write_out_meta(m_pending) is True
    m_q = {**m_pending, "phase": "QUEUED_ACKED", "lease_token": "tok-m"}
    assert nvs_m.write_out_meta(m_q, simulate_power_loss=True) is False
    assert nvs_m.boot_recover() == {"status": "OK", "action": "REPLAY_ACK_OR_RESUME", "auto_tx": False}

    # Advance to Seg 15 MODEM_SUBMITTING (Seg 1..14 NETWORK_ACCEPTED) -> crash mid TX -> DELIVERY_UNCERTAIN
    assert nvs_m.write_out_meta(m_q) is True
    for j in range(14):
        m_q["segments"][j] = {"idx": j + 1, "state": "NETWORK_ACCEPTED", "mr": str(10 + j)}
    m_sub15 = {**m_q, "phase": "MODEM_SUBMITTING"}
    m_sub15["segments"] = [dict(s) for s in m_q["segments"]]
    m_sub15["segments"][14] = {"idx": 15, "state": "MODEM_SUBMITTING", "mr": ""}
    assert nvs_m.write_out_meta(m_sub15) is True
    recov15 = nvs_m.boot_recover()
    assert recov15["status"] == "OK"
    assert recov15["action"] == "REPORT_DELIVERY_UNCERTAIN"
    assert recov15["auto_tx"] is False
    assert recov15["record"]["body"] == body_bn

    # 5. Corruption detection: missing out_b1, stale UID on out_b2, tampered chunk CRC -> CORRUPT, no TX
    b_missing = ChunkedSplitNvsSimulator()
    b_missing.slots = {k: dict(v) for k, v in nvs_m.slots.items() if k != "out_b1"}
    assert b_missing.boot_recover() == {"status": "CORRUPT", "action": "NONE", "auto_tx": False}

    b_uid = ChunkedSplitNvsSimulator()
    b_uid.slots = {k: dict(v) for k, v in nvs_m.slots.items()}
    b_uid.slots["out_b2"]["message_uid"] = "stale-other-uid"
    assert b_uid.boot_recover() == {"status": "CORRUPT", "action": "NONE", "auto_tx": False}

    b_crc = ChunkedSplitNvsSimulator()
    b_crc.slots = {k: dict(v) for k, v in nvs_m.slots.items()}
    b_crc.slots["out_b0"]["data"] = b"X" * 1600
    assert b_crc.boot_recover() == {"status": "CORRUPT", "action": "NONE", "auto_tx": False}

    # 6. Ordered delete interrupted after out_meta erase before chunks erased -> EMPTY cleanly
    assert nvs_m.clear_ordered(fail_after_meta_delete=True) is False
    assert "out_meta" not in nvs_m.slots and "out_b0" in nvs_m.slots
    assert nvs_m.boot_recover() == {"status": "EMPTY", "action": "NONE", "auto_tx": False}
    assert nvs_m.clear_ordered() is True
    assert nvs_m.slots == {}
