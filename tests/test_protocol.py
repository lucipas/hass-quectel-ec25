"""Parser/chunking tests. Run: python3 -m pytest tests/ -q"""

import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).parent.parent / "custom_components" / "quectel_ec25")
)

from protocol import (  # noqa: E402
    chunk_sms,
    count_cmgl_entries,
    is_valid_phone,
    normalize_phone,
    parse_cmti,
    parse_cops,
    parse_cpms,
    parse_csq,
    parse_registration,
    sanitize_gsm,
)


def test_parse_csq():
    assert parse_csq("+CSQ: 26,99") == (26, -61, 84)
    assert parse_csq("+CSQ: 0,0") == (0, -113, 0)
    assert parse_csq("+CSQ: 31,0") == (31, -51, 100)
    assert parse_csq("+CSQ: 99,99") == (None, None, None)
    assert parse_csq("garbage") == (None, None, None)


def test_parse_cops():
    assert parse_cops('+COPS: 0,0,"T-Mobile",7') == "T-Mobile"
    assert parse_cops("+COPS: 0") is None


def test_parse_registration():
    assert parse_registration("+CEREG: 0,1") == "home"
    assert parse_registration("+CREG: 0,5") == "roaming"
    assert parse_registration("+CREG: 0,2") == "searching"
    assert parse_registration("+CREG: 0,3") == "denied"


def test_parse_cpms():
    assert parse_cpms('+CPMS: "ME",3,50,"ME",3,50,"ME",3,50') == (3, 50)


def test_count_cmgl_and_cmti():
    lines = [
        '+CMGL: 1,"REC UNREAD","+15551234567",,"26/12/27,10:00:00-20"',
        "hello",
        '+CMGL: 2,"REC UNREAD","+15557654321",,"26/12/27,10:01:00-20"',
        "world",
    ]
    assert count_cmgl_entries(lines) == 2
    assert parse_cmti('+CMTI: "ME",4') == 4
    assert parse_cmti("+CSQ: 20,0") is None


def test_phone():
    assert normalize_phone("+1 (555) 123-4567") == "+15551234567"
    assert normalize_phone("555-123-4567") == "5551234567"
    assert is_valid_phone("+15551234567")
    assert not is_valid_phone("123")


def test_sanitize_and_chunk():
    # é is in the GSM alphabet and survives; emoji becomes ?
    assert sanitize_gsm("café 🔥 leak") == "café ? leak"
    assert sanitize_gsm("naïve") == "naive"
    assert chunk_sms("short") == ["short"]
    chunks = chunk_sms("word " * 80)
    assert len(chunks) > 1
    assert all(len(c) <= 160 for c in chunks)
    assert chunks[0].startswith("(1/")
