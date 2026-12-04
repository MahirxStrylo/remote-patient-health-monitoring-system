"""
app/utils/phone.py
Shared E.164 phone normalization and comparison helpers while keeping raw
modem-reported caller ID strings intact for clinical & audit preservation.
"""
from __future__ import annotations

import re
from typing import Optional

from app.core.config import settings

_PHONE_VALID_RE = re.compile(r"^\+?[0-9]{7,15}$")
_E164_VALID_RE = re.compile(r"^\+[1-9][0-9]{6,14}$")


def normalize_phone_e164(
    raw: Optional[str],
    default_country_code: Optional[str] = None,
    *,
    strict: bool = True,
) -> Optional[str]:
    """
    Normalize a phone number toward international E.164 format where possible.
    - Strips formatting whitespace, hyphens, parentheses, and dots.
    - Converts IDD '00' prefix to '+'.
    - Converts national trunk '0...' numbers using DEFAULT_PHONE_COUNTRY_CODE (e.g. '+880').
    - Preserves country-prefixed digits like '88017...' as '+88017...'.
    - For numbers lacking an explicit or inferable country code, retains normalized digits.
    """
    if raw is None:
        return None
    cleaned = (
        raw.strip()
        .replace(" ", "")
        .replace("-", "")
        .replace("(", "")
        .replace(")", "")
        .replace(".", "")
    )
    if not cleaned:
        return None

    if cleaned.startswith("00"):
        cleaned = "+" + cleaned[2:]

    if not _PHONE_VALID_RE.match(cleaned):
        if strict:
            raise ValueError(
                "Phone number must contain 7–15 digits with optional leading '+' (e.g. '+8801712345678')."
            )
        return raw.strip()

    cc = (
        default_country_code
        if default_country_code is not None
        else settings.DEFAULT_PHONE_COUNTRY_CODE
    )
    cc_norm = cc.strip() if cc else ""
    if cc_norm and not cc_norm.startswith("+"):
        cc_norm = "+" + cc_norm
    cc_digits = cc_norm.lstrip("+")

    if cleaned.startswith("+"):
        return cleaned if _E164_VALID_RE.match(cleaned) else cleaned

    # National leading-0 format -> replace trunk '0' with default country code if configured
    if cleaned.startswith("0") and len(cleaned) >= 8 and cc_norm:
        candidate = f"{cc_norm}{cleaned[1:]}"
        if _E164_VALID_RE.match(candidate):
            return candidate

    # Country digits supplied without leading '+' (e.g. '8801712345678')
    if cc_digits and cleaned.startswith(cc_digits) and len(cleaned) >= len(cc_digits) + 7:
        candidate = f"+{cleaned}"
        if _E164_VALID_RE.match(candidate):
            return candidate

    return cleaned


def digits_only(phone: Optional[str]) -> str:
    if not phone:
        return ""
    return "".join(ch for ch in phone if ch.isdigit())


def phones_match(phone_a: Optional[str], phone_b: Optional[str]) -> Optional[bool]:
    """
    Compare two phone numbers after E.164 normalization where possible, falling back
    to trailing 10 national significant digits for unprefixed legacy entries.
    Returns None if either number is absent.
    """
    norm_a = normalize_phone_e164(phone_a, strict=False)
    norm_b = normalize_phone_e164(phone_b, strict=False)
    if not norm_a or not norm_b:
        return None
    if norm_a == norm_b:
        return True
    da = digits_only(norm_a)
    db_num = digits_only(norm_b)
    if not da or not db_num:
        return None
    if da == db_num:
        return True
    if len(da) >= 10 and len(db_num) >= 10:
        return da[-10:] == db_num[-10:]
    return False
