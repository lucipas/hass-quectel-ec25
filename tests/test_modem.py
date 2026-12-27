"""Daemon tests against a scripted fake serial port. No hardware needed."""

import sys
import time
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).parent.parent / "custom_components" / "quectel_ec25")
)

from modem import SerialModem  # noqa: E402


class FakeSerial:
    """Answers AT commands from a script; handles the CMGS prompt dance."""

    def __init__(self, script: dict[str, bytes]):
        self.script = script
        self.buffer = b""
        self.written: list[bytes] = []
        self.closed = False

    @property
    def in_waiting(self) -> int:
        return len(self.buffer)

    def reset_input_buffer(self) -> None:
        pass  # keep scripted URCs; real code only drops stale bytes

    def write(self, data: bytes) -> int:
        self.written.append(data)
        text = data.decode(errors="replace")
        if text.startswith("AT+CMGS="):
            self.buffer += b"\r\n> "
        elif data.endswith(b"\x1a"):
            self.buffer += b"\r\n+CMGS: 42\r\n\r\nOK\r\n"
        else:
            command = text.strip()
            self.buffer += self.script.get(command, b"\r\nOK\r\n")
        return len(data)

    def read(self, size: int = 1) -> bytes:
        if not self.buffer:
            time.sleep(0.01)
            return b""
        chunk, self.buffer = self.buffer[:size], self.buffer[size:]
        return chunk

    def close(self) -> None:
        self.closed = True


SCRIPT = {
    "AT+CPIN?": b"\r\n+CPIN: READY\r\n\r\nOK\r\n",
    "AT+CSQ": b"\r\n+CSQ: 26,99\r\n\r\nOK\r\n",
    "AT+COPS?": b'\r\n+COPS: 0,0,"T-Mobile",7\r\n\r\nOK\r\n',
    "AT+CEREG?": b"\r\n+CEREG: 0,1\r\n\r\nOK\r\n",
    "AT+CPMS?": b'\r\n+CPMS: "ME",3,50,"ME",3,50,"ME",3,50\r\n\r\nOK\r\n',
    'AT+CMGL="REC UNREAD"': (
        b'\r\n+CMGL: 1,"REC UNREAD","+15551234567",,"26/12/27,10:00:00-20"\r\n'
        b"hello\r\n"
        b'\r\n+CMGL: 2,"REC UNREAD","+15557654321",,"26/12/27,10:01:00-20"\r\n'
        b"world\r\n\r\nOK\r\n"
    ),
}


def make_modem(received: list[int] | None = None):
    fake = FakeSerial(SCRIPT)
    modem = SerialModem(
        "/dev/fake",
        serial_factory=lambda port, baud: fake,
        on_sms_received=(received.append if received is not None else None),
    )
    modem.start()
    return modem, fake


def test_poll_and_unread_seed():
    modem, _fake = make_modem()
    try:
        status = modem.poll()
        assert status.available
        assert status.sim_ready
        assert status.registered and status.registration == "home"
        assert status.carrier == "T-Mobile"
        assert status.signal_dbm == -61
        assert status.stored_messages == 3 and status.storage_total == 50
        assert status.unread_messages == 2  # seeded from REC UNREAD listing
    finally:
        modem.stop()


def test_send_sms():
    modem, fake = make_modem()
    try:
        modem.poll()
        refs = modem.send_sms("+1 (555) 123-4567", "Critical: leak")
        assert refs == [42]
        assert b'AT+CMGS="+15551234567"\r' in fake.written
        assert b"Critical: leak\x1a" in fake.written
    finally:
        modem.stop()


def test_incoming_cmti_increments_unread_and_mark_read_resets():
    received: list[int] = []
    modem, fake = make_modem(received)
    try:
        modem.poll()
        fake.buffer += b'\r\n+CMTI: "ME",7\r\n'
        deadline = time.time() + 3
        while time.time() < deadline and not received:
            time.sleep(0.05)
        assert received == [7]
        assert modem.poll().unread_messages == 3
        modem.mark_read()
        assert modem.poll().unread_messages == 0
    finally:
        modem.stop()
