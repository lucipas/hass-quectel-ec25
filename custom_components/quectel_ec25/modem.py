"""Serial daemon for a Quectel EC25-AF (or similar AT-command modem).

One background thread owns the serial port. All AT exchanges are queued
jobs on that thread, so a poll, an SMS send, and unsolicited result codes
(+CMTI incoming-SMS indications) never interleave on the wire. Callers
use the blocking ``poll()`` / ``send_sms()`` API from an executor thread;
the daemon itself never blocks the Home Assistant event loop.

Unread-count semantics: ``AT+CMGL="REC UNREAD"`` marks messages read as a
side effect of listing them, so it is used exactly once at startup to seed
the count. After that the count is maintained from +CMTI indications and
reset by ``mark_read()``. The modem-side flags and this count can drift if
another program reads the storage; this daemon assumes it owns the port.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from concurrent.futures import Future
from typing import Any, Callable

try:
    from .protocol import (
        ModemStatus,
        chunk_sms,
        count_cmgl_entries,
        normalize_phone,
        parse_cmti,
        parse_cops,
        parse_cpms,
        parse_csq,
        parse_registration,
    )
except ImportError:  # direct module load in tests, outside the HA package
    from protocol import (  # type: ignore[no-redef]
        ModemStatus,
        chunk_sms,
        count_cmgl_entries,
        normalize_phone,
        parse_cmti,
        parse_cops,
        parse_cpms,
        parse_csq,
        parse_registration,
    )

_LOGGER = logging.getLogger(__name__)

COMMAND_TIMEOUT = 10.0
SMS_TIMEOUT = 60.0
RECONNECT_DELAY = 5.0


class ModemError(Exception):
    """Raised when an AT exchange fails or the modem is unreachable."""


def _default_serial_factory(port: str, baudrate: int) -> Any:
    import serial  # pyserial, declared in manifest requirements

    return serial.Serial(port, baudrate, timeout=0.2, write_timeout=5)


class SerialModem:
    """Thread-owning AT modem daemon."""

    def __init__(
        self,
        port: str,
        baudrate: int = 115200,
        serial_factory: Callable[[str, int], Any] | None = None,
        on_sms_received: Callable[[int], None] | None = None,
    ) -> None:
        self._port = port
        self._baudrate = baudrate
        self._factory = serial_factory or _default_serial_factory
        self._on_sms_received = on_sms_received
        self._jobs: queue.Queue[tuple[Callable[[], Any], Future]] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._serial: Any = None
        self._unread = 0
        self._status = ModemStatus()

    # -- lifecycle -------------------------------------------------------

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name="quectel-ec25-daemon", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
            self._thread = None
        self._close()

    @property
    def status(self) -> ModemStatus:
        return self._status

    # -- public blocking API (call from an executor) ---------------------

    def _submit(self, fn: Callable[[], Any], timeout: float) -> Any:
        if not self._thread or not self._thread.is_alive():
            raise ModemError("modem daemon is not running")
        future: Future = Future()
        self._jobs.put((fn, future))
        try:
            return future.result(timeout=timeout)
        except TimeoutError as err:
            raise ModemError(f"modem operation timed out after {timeout}s") from err

    def poll(self) -> ModemStatus:
        return self._submit(self._poll_locked, timeout=COMMAND_TIMEOUT * 6)

    def send_sms(self, number: str, message: str) -> list[int]:
        """Send an SMS (chunked if long). Returns modem message references."""
        chunks = chunk_sms(message)
        if not chunks:
            raise ModemError("empty message")
        return self._submit(
            lambda: [self._send_one_locked(number, chunk) for chunk in chunks],
            timeout=SMS_TIMEOUT * len(chunks) + 10,
        )

    def mark_read(self) -> None:
        self._submit(self._mark_read_locked, timeout=COMMAND_TIMEOUT * 3)

    def delete_all_messages(self) -> None:
        def _delete() -> None:
            self._command("AT+CMGD=1,4")  # delete all in preferred storage
            self._unread = 0

        self._submit(_delete, timeout=COMMAND_TIMEOUT * 3)

    # -- daemon thread ----------------------------------------------------

    def _run(self) -> None:
        while not self._stop.is_set():
            if self._serial is None:
                try:
                    self._connect()
                except Exception as err:  # noqa: BLE001 - daemon must survive
                    self._status = ModemStatus(
                        available=False, unread_messages=self._unread,
                        last_error=str(err),
                    )
                    _LOGGER.debug("modem connect failed: %s", err)
                    self._fail_queued_jobs(err)
                    self._stop.wait(RECONNECT_DELAY)
                    continue
            try:
                fn, future = self._jobs.get(timeout=0.5)
            except queue.Empty:
                self._drain_urcs()
                continue
            try:
                future.set_result(fn())
            except Exception as err:  # noqa: BLE001
                future.set_exception(err)
                if isinstance(err, (OSError, ModemError)):
                    # A wedged port is best fixed by reopening it.
                    _LOGGER.debug("modem job failed, will reconnect: %s", err)
                    self._close()
        self._close()

    def _fail_queued_jobs(self, err: Exception) -> None:
        while True:
            try:
                _fn, future = self._jobs.get_nowait()
            except queue.Empty:
                return
            future.set_exception(ModemError(f"modem unavailable: {err}"))

    def _close(self) -> None:
        if self._serial is not None:
            try:
                self._serial.close()
            except Exception:  # noqa: BLE001
                pass
            self._serial = None

    def _connect(self) -> None:
        self._serial = self._factory(self._port, self._baudrate)
        try:
            self._command("AT", timeout=5)
            self._command("ATE0")  # echo off
            self._try_command("AT+CMEE=2")  # verbose errors
            self._command("AT+CMGF=1")  # SMS text mode
            self._try_command('AT+CSCS="GSM"')
            # +CMTI indications for incoming SMS, stored not pushed.
            self._try_command("AT+CNMI=2,1,0,0,0")
            # Prefer modem storage; fall back to SIM storage.
            try:
                self._command('AT+CPMS="ME","ME","ME"')
            except ModemError:
                self._command('AT+CPMS="SM","SM","SM"')
            # Seed the unread count once (listing marks them read modem-side;
            # the daemon count is authoritative from here on).
            lines = self._command('AT+CMGL="REC UNREAD"', timeout=15)
            self._unread = count_cmgl_entries(lines)
            _LOGGER.info(
                "modem connected on %s, %d unread message(s) seeded",
                self._port, self._unread,
            )
        except Exception:
            self._close()
            raise

    # -- AT exchange primitives (daemon thread only) ----------------------

    def _read_until(self, deadline: float, want_prompt: bool = False) -> list[str]:
        """Read lines until OK/ERROR (or the CMGS '>' prompt)."""
        lines: list[str] = []
        buf = b""
        while time.monotonic() < deadline:
            chunk = self._serial.read(1)
            if not chunk:
                continue
            buf += chunk
            if want_prompt and buf.rstrip().endswith(b">"):
                return lines
            if buf.endswith(b"\n"):
                line = buf.decode("utf-8", errors="replace").strip()
                buf = b""
                if not line:
                    continue
                if line == "OK":
                    return lines
                if line == "ERROR" or line.startswith(("+CME ERROR", "+CMS ERROR")):
                    raise ModemError(line)
                index = parse_cmti(line)
                if index is not None:
                    self._note_incoming(index)
                    continue
                lines.append(line)
        raise ModemError("timed out waiting for modem response")

    def _command(self, command: str, timeout: float = COMMAND_TIMEOUT) -> list[str]:
        self._serial.reset_input_buffer()
        self._serial.write((command + "\r").encode())
        return self._read_until(time.monotonic() + timeout)

    def _try_command(self, command: str) -> list[str]:
        try:
            return self._command(command)
        except ModemError as err:
            _LOGGER.debug("optional command %s failed: %s", command, err)
            return []

    def _drain_urcs(self) -> None:
        """Idle-time read so +CMTI lands promptly between polls."""
        try:
            waiting = getattr(self._serial, "in_waiting", 0)
            if not waiting:
                return
            data = self._serial.read(waiting)
        except Exception:  # noqa: BLE001
            self._close()
            return
        for raw in data.decode("utf-8", errors="replace").splitlines():
            index = parse_cmti(raw.strip())
            if index is not None:
                self._note_incoming(index)

    def _note_incoming(self, index: int) -> None:
        self._unread += 1
        self._status.unread_messages = self._unread
        _LOGGER.info("incoming SMS at index %d (%d unread)", index, self._unread)
        if self._on_sms_received:
            try:
                self._on_sms_received(index)
            except Exception:  # noqa: BLE001
                _LOGGER.exception("on_sms_received callback failed")

    # -- operations (daemon thread only) ----------------------------------

    def _poll_locked(self) -> ModemStatus:
        status = ModemStatus(available=True, unread_messages=self._unread)
        cpin = self._try_command("AT+CPIN?")
        status.sim_ready = any("READY" in line for line in cpin)
        for line in self._try_command("AT+CSQ"):
            status.rssi, status.signal_dbm, status.signal_percent = parse_csq(line)
        for line in self._try_command("AT+COPS?"):
            status.carrier = parse_cops(line) or status.carrier
        registration = None
        for cmd in ("AT+CEREG?", "AT+CREG?"):
            for line in self._try_command(cmd):
                registration = parse_registration(line) or registration
            if registration in ("home", "roaming"):
                break
        status.registration = registration or "unknown"
        status.registered = status.registration in ("home", "roaming")
        for line in self._try_command("AT+CPMS?"):
            status.stored_messages, status.storage_total = parse_cpms(line)
        self._status = status
        return status

    def _send_one_locked(self, number: str, text: str) -> int:
        number = normalize_phone(number)
        self._serial.reset_input_buffer()
        self._serial.write(f'AT+CMGS="{number}"\r'.encode())
        self._read_until(time.monotonic() + COMMAND_TIMEOUT, want_prompt=True)
        # Message body terminated by Ctrl-Z; no CR (it would join the text).
        self._serial.write(text.encode("utf-8", errors="replace") + b"\x1a")
        lines = self._read_until(time.monotonic() + SMS_TIMEOUT)
        for line in lines:
            if line.startswith("+CMGS:"):
                try:
                    return int(line.split(":", 1)[1].strip())
                except ValueError:
                    break
        return -1

    def _mark_read_locked(self) -> None:
        # Listing REC UNREAD flips them to REC READ modem-side.
        self._try_command('AT+CMGL="REC UNREAD"')
        self._unread = 0
        self._status.unread_messages = 0
