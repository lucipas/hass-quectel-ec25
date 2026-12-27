"""Config flow: serial port, recipients, poll interval."""

from __future__ import annotations

import re
from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResult

from .const import (
    CONF_BAUDRATE,
    CONF_POLL_INTERVAL,
    CONF_PORT,
    CONF_RECIPIENTS,
    CONF_VALIDATE,
    DEFAULT_BAUDRATE,
    DEFAULT_POLL_INTERVAL,
    DEFAULT_PORT,
    DOMAIN,
)
from .modem import ModemError, SerialModem
from .protocol import is_valid_phone, normalize_phone


def parse_recipients(raw: str) -> list[str]:
    """Comma/semicolon/newline separated; HA dialogs eat Shift+Enter."""
    numbers = [normalize_phone(p) for p in re.split(r"[,;\n]+", raw) if p.strip()]
    return [n for n in numbers if is_valid_phone(n)]


def _validate_modem(port: str, baudrate: int) -> None:
    """Blocking AT handshake; run in executor. Raises ModemError."""
    modem = SerialModem(port, baudrate)
    modem.start()
    try:
        status = modem.poll()
        if not status.available:
            raise ModemError(status.last_error or "modem did not answer")
    finally:
        modem.stop()


class QuectelConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    def async_get_options_flow(entry):
        return QuectelOptionsFlow(entry)

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            recipients = parse_recipients(user_input[CONF_RECIPIENTS])
            if not recipients:
                errors[CONF_RECIPIENTS] = "no_valid_recipients"
            else:
                await self.async_set_unique_id(user_input[CONF_PORT])
                self._abort_if_unique_id_configured()
                if user_input.get(CONF_VALIDATE, True):
                    try:
                        await self.hass.async_add_executor_job(
                            _validate_modem,
                            user_input[CONF_PORT],
                            user_input[CONF_BAUDRATE],
                        )
                    except ModemError:
                        errors["base"] = "cannot_connect"
                if not errors:
                    return self.async_create_entry(
                        title="Cellular Modem (EC25)",
                        data={
                            CONF_PORT: user_input[CONF_PORT],
                            CONF_BAUDRATE: user_input[CONF_BAUDRATE],
                            CONF_RECIPIENTS: recipients,
                            CONF_POLL_INTERVAL: user_input[CONF_POLL_INTERVAL],
                        },
                    )
        schema = vol.Schema(
            {
                vol.Required(CONF_PORT, default=DEFAULT_PORT): str,
                vol.Required(CONF_BAUDRATE, default=DEFAULT_BAUDRATE): int,
                vol.Required(CONF_RECIPIENTS): str,
                vol.Required(
                    CONF_POLL_INTERVAL, default=DEFAULT_POLL_INTERVAL
                ): vol.All(int, vol.Range(min=15, max=3600)),
                vol.Optional(CONF_VALIDATE, default=True): bool,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)


class QuectelOptionsFlow(config_entries.OptionsFlow):
    """Edit recipients and poll interval after setup."""

    def __init__(self, entry) -> None:
        self._entry = entry

    async def async_step_init(self, user_input=None):
        errors: dict[str, str] = {}
        if user_input is not None:
            recipients = parse_recipients(user_input[CONF_RECIPIENTS])
            if not recipients:
                errors[CONF_RECIPIENTS] = "no_valid_recipients"
            else:
                return self.async_create_entry(
                    title="",
                    data={
                        CONF_RECIPIENTS: recipients,
                        CONF_POLL_INTERVAL: user_input[CONF_POLL_INTERVAL],
                    },
                )
        current_recipients = self._entry.options.get(
            CONF_RECIPIENTS, self._entry.data.get(CONF_RECIPIENTS, [])
        )
        current_interval = self._entry.options.get(
            CONF_POLL_INTERVAL,
            self._entry.data.get(CONF_POLL_INTERVAL, DEFAULT_POLL_INTERVAL),
        )
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_RECIPIENTS, default=", ".join(current_recipients)
                ): str,
                vol.Required(CONF_POLL_INTERVAL, default=current_interval): vol.All(
                    int, vol.Range(min=15, max=3600)
                ),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
