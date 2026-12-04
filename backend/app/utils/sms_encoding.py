"""
app/utils/sms_encoding.py
GSM 03.38 (GSM-7 + Extension Table) vs Standard GSM UCS-2 (BMP U+0000..U+FFFF)
encoding planner and strict Unicode validator for SIM800L PDU-mode SMS.

Design rules:
- Bangla Unicode (U+0980..U+09FF) and all Basic Multilingual Plane (BMP) codepoints
  (U+0000..U+FFFF) encode safely as 16-bit GSM UCS-2 (`DCS=0x08`).
- Supplementary Unicode codepoints (> U+FFFF, requiring UTF-16 surrogate pairs in UTF-16)
  are NOT standard GSM UCS-2 and are explicitly rejected unless modem/network support
  is demonstrated.
- GSM-7 single SMS = 160 septets; concatenated GSM-7 (6-byte UDH) = 153 septets/segment,
  with extended characters (`^{}\\[~]|€` + `\\f`) counting as 2 septets and never split
  across segment boundaries.
- UCS-2 single SMS = 70 BMP code units; concatenated UCS-2 (6-byte UDH) = 67 units/segment.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Literal

SMS_MAX_BODY_CHARS = 1600
GSM7_SINGLE_LIMIT = 160
GSM7_CONCAT_LIMIT = 153
UCS2_SINGLE_LIMIT = 70
UCS2_CONCAT_LIMIT = 67

# Standard GSM 03.38 default 7-bit alphabet (128 entries; 0x1B is ESC to extension table)
GSM7_BASIC_CHARS: frozenset[str] = frozenset(
    "@£$¥èéùìòÇ\nØø\rÅå"
    "Δ_ΦΓΛΩΠΨΣΘΞ\x1bÆæßÉ"
    " !\"#¤%&'()*+,-./"
    "0123456789:;<=>?"
    "¡ABCDEFGHIJKLMNO"
    "PQRSTUVWXYZÄÖÑÜ§"
    "¿abcdefghijklmno"
    "pqrstuvwxyzäöñüà"
)

# GSM 03.38 extension table characters (require ESC 0x1B + ext code = 2 septets)
GSM7_EXTENSION_CHARS: frozenset[str] = frozenset("\f^{}\\[~]|€")


@dataclass(frozen=True)
class SmsEncodingPlan:
    encoding: Literal["GSM7", "UCS2"]
    char_count: int
    unit_count: int
    total_segments: int
    segment_capacity: int
    segment_unit_counts: List[int]


def _validate_bmp_and_length(body: str) -> None:
    if not body:
        raise ValueError("Message body cannot be empty.")
    if len(body) > SMS_MAX_BODY_CHARS:
        raise ValueError(
            f"Message body length ({len(body)}) exceeds maximum allowed {SMS_MAX_BODY_CHARS} characters."
        )
    for idx, ch in enumerate(body):
        cp = ord(ch)
        if cp > 0xFFFF:
            raise ValueError(
                f"Unsupported non-BMP / surrogate-pair character U+{cp:X} at position {idx + 1}. "
                "SIM800L standard GSM UCS-2 supports BMP characters (U+0000..U+FFFF, including Bangla) only."
            )
        # Reject isolated UTF-16 surrogates (0xD800..0xDFFF)
        if 0xD800 <= cp <= 0xDFFF:
            raise ValueError(
                f"Invalid UTF-16 surrogate codepoint U+{cp:04X} at position {idx + 1}; rejected."
            )


def _gsm7_char_septets(ch: str) -> int:
    if ch in GSM7_BASIC_CHARS and ch != "\x1b":
        return 1
    if ch in GSM7_EXTENSION_CHARS:
        return 2
    return 0


def plan_sms_segments(body: str) -> SmsEncodingPlan:
    """
    Validate message characters and compute GSM-7 vs GSM UCS-2 segment layout
    accounting for GSM-7 extension 2-septet characters and 6-byte UDH overhead.
    """
    _validate_bmp_and_length(body)

    septet_costs = [_gsm7_char_septets(ch) for ch in body]
    is_pure_gsm7 = all(cost > 0 for cost in septet_costs)

    if is_pure_gsm7:
        total_septets = sum(septet_costs)
        if total_septets <= GSM7_SINGLE_LIMIT:
            return SmsEncodingPlan(
                encoding="GSM7",
                char_count=len(body),
                unit_count=total_septets,
                total_segments=1,
                segment_capacity=GSM7_SINGLE_LIMIT,
                segment_unit_counts=[total_septets],
            )

        # Split strictly on character boundary without breaking 2-septet ESC+ext pairs
        seg_counts: List[int] = []
        current = 0
        for cost in septet_costs:
            if current + cost > GSM7_CONCAT_LIMIT:
                seg_counts.append(current)
                current = cost
            else:
                current += cost
        if current > 0:
            seg_counts.append(current)

        return SmsEncodingPlan(
            encoding="GSM7",
            char_count=len(body),
            unit_count=total_septets,
            total_segments=len(seg_counts),
            segment_capacity=GSM7_CONCAT_LIMIT,
            segment_unit_counts=seg_counts,
        )

    # Otherwise: standard GSM UCS-2 (all BMP codepoints U+0000..U+FFFF -> 1 UCS-2 unit/char)
    unit_count = len(body)
    if unit_count <= UCS2_SINGLE_LIMIT:
        return SmsEncodingPlan(
            encoding="UCS2",
            char_count=unit_count,
            unit_count=unit_count,
            total_segments=1,
            segment_capacity=UCS2_SINGLE_LIMIT,
            segment_unit_counts=[unit_count],
        )

    seg_counts = []
    remaining = unit_count
    while remaining > 0:
        take = min(UCS2_CONCAT_LIMIT, remaining)
        seg_counts.append(take)
        remaining -= take

    return SmsEncodingPlan(
        encoding="UCS2",
        char_count=unit_count,
        unit_count=unit_count,
        total_segments=len(seg_counts),
        segment_capacity=UCS2_CONCAT_LIMIT,
        segment_unit_counts=seg_counts,
    )
