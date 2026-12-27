"""Pure AT-response parsing helpers. No Home Assistant imports.

Kept dependency-free so the parsing/chunking logic is unit-testable
without a modem or a running HA instance.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


@dataclass
class ModemStatus:
    """Snapshot of modem state from one poll cycle."""

    available: bool = False
    sim_ready: bool = False
    registered: bool = False
    registration: str = "unknown"  # home | roaming | searching | denied | unknown
    carrier: str | None = None
    rssi: int | None = None  # raw +CSQ value 0-31, 99 = unknown
    signal_dbm: int | None = None
    signal_percent: int | None = None
    stored_messages: int | None = None
    storage_total: int | None = None
    unread_messages: int = 0
    last_error: str | None = None


_REGISTRATION = {
    0: "not_registered",
    1: "home",
    2: "searching",
    3: "denied",
    4: "unknown",
    5: "roaming",
}


def parse_csq(line: str) -> tuple[int | None, int | None, int | None]:
    """Parse ``+CSQ: <rssi>,<ber>`` -> (rssi, dBm, percent).

    rssi 0 = -113 dBm or less, 31 = -51 dBm or more, 99 = unknown.
    Each step is 2 dB.
    """
    m = re.search(r"\+CSQ:\s*(\d+)\s*,\s*(\d+)", line)
    if not m:
        return None, None, None
    rssi = int(m.group(1))
    if rssi == 99:
        return None, None, None
    rssi = max(0, min(31, rssi))
    dbm = -113 + 2 * rssi
    percent = round(rssi / 31 * 100)
    return rssi, dbm, percent


def parse_cops(line: str) -> str | None:
    """Parse ``+COPS: 0,0,"T-Mobile",7`` -> ``T-Mobile`` (None if absent)."""
    m = re.search(r'\+COPS:\s*\d+\s*,\s*\d+\s*,\s*"([^"]*)"', line)
    if not m or not m.group(1).strip():
        return None
    return m.group(1).strip()


def parse_registration(line: str) -> str | None:
    """Parse ``+CREG: 0,1`` / ``+CEREG: 0,5`` -> home/roaming/..."""
    m = re.search(r"\+C(?:E)?REG:\s*\d+\s*,\s*(\d+)", line)
    if not m:
        return None
    return _REGISTRATION.get(int(m.group(1)), "unknown")


def parse_cpms(line: str) -> tuple[int | None, int | None]:
    """Parse ``+CPMS: "ME",3,50,"ME",3,50,"ME",3,50`` -> (used, total)."""
    m = re.search(r'\+CPMS:\s*"[^"]*"\s*,\s*(\d+)\s*,\s*(\d+)', line)
    if not m:
        return None, None
    return int(m.group(1)), int(m.group(2))


def count_cmgl_entries(lines: list[str]) -> int:
    """Count message headers in an ``AT+CMGL=...`` text-mode listing."""
    return sum(1 for line in lines if line.startswith("+CMGL:"))


def parse_cmti(line: str) -> int | None:
    """Parse unsolicited ``+CMTI: "ME",4`` -> storage index 4."""
    m = re.search(r'\+CMTI:\s*"[^"]*"\s*,\s*(\d+)', line)
    return int(m.group(1)) if m else None


def normalize_phone(raw: str) -> str:
    """Normalize a phone number for AT+CMGS: keep leading +, digits only."""
    raw = raw.strip()
    digits = re.sub(r"\D", "", raw)
    if raw.startswith("+"):
        return "+" + digits
    return digits


def is_valid_phone(raw: str) -> bool:
    number = normalize_phone(raw)
    digits = number.lstrip("+")
    return 7 <= len(digits) <= 15


# GSM 03.38 default alphabet is roughly ASCII plus a few extras. Anything
# outside it would need UCS2/PDU mode, which this integration deliberately
# avoids; transliterate accents and drop the rest rather than fail an alert.
_GSM_EXTRA = set("£¥èéùìòÇØøÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ¤¡ÄÖÑÜ§¿äöñüà")


def sanitize_gsm(text: str) -> str:
    out: list[str] = []
    for ch in text:
        if ch in ("\n", "\r", "\t"):
            out.append("\n" if ch != "\t" else " ")
        elif 0x20 <= ord(ch) <= 0x7E or ch in _GSM_EXTRA:
            out.append(ch)
        else:
            decomposed = unicodedata.normalize("NFKD", ch)
            ascii_part = "".join(c for c in decomposed if ord(c) < 128)
            out.append(ascii_part if ascii_part else "?")
    return "".join(out).strip()


def chunk_sms(text: str, limit: int = 160) -> list[str]:
    """Split a message into SMS-sized chunks.

    Text mode has no concatenated-SMS support here, so long alerts go out
    as multiple messages with a ``(i/n)`` prefix.
    """
    text = sanitize_gsm(text)
    if len(text) <= limit:
        return [text] if text else []
    # Reserve room for the "(12/12) " prefix.
    body_limit = limit - 8
    chunks: list[str] = []
    remaining = text
    while remaining:
        if len(remaining) <= body_limit:
            chunks.append(remaining)
            break
        cut = remaining.rfind(" ", 0, body_limit)
        if cut <= 0:
            cut = body_limit
        chunks.append(remaining[:cut].rstrip())
        remaining = remaining[cut:].lstrip()
    total = len(chunks)
    return [f"({i + 1}/{total}) {chunk}" for i, chunk in enumerate(chunks)]
