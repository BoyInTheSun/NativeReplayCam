"""Config flow for NativeReplayCam."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers import config_validation as cv

from .const import (
    CONF_CHANNEL,
    CONF_ENABLE_WEBRTC,
    CONF_GO2RTC_URL,
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_RECORDING_DIR,
    CONF_REPLAY_SOURCE,
    CONF_SCAN_INTERVAL,
    CONF_STREAM_PROFILE,
    CONF_USERNAME,
    DEFAULT_CHANNEL,
    DEFAULT_GO2RTC_URL,
    DEFAULT_PORT,
    DEFAULT_REPLAY_SOURCE,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_STREAM_PROFILE,
    DOMAIN,
    REPLAY_SOURCES,
)
from .onvif.client import OnvifAuthError, OnvifClient, OnvifConnectionError
from .sdk import detect_brand

_LOGGER = logging.getLogger(__name__)

_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): str,
        vol.Required(CONF_PORT, default=DEFAULT_PORT): cv.port,
        vol.Required(CONF_USERNAME): str,
        vol.Required(CONF_PASSWORD): str,
        vol.Optional(CONF_CHANNEL, default=DEFAULT_CHANNEL): vol.All(
            cv.positive_int, vol.Range(min=1, max=64)
        ),
        vol.Optional(CONF_NAME): str,
    }
)


async def validate_input(hass: Any, user_input: dict[str, Any]) -> dict[str, Any]:
    """Validate user input by connecting to the ONVIF device.

    Returns identifying information used for the title, unique id and brand
    auto-detection.
    """
    client = OnvifClient(
        host=user_input[CONF_HOST],
        port=user_input[CONF_PORT],
        username=user_input[CONF_USERNAME],
        password=user_input[CONF_PASSWORD],
    )
    info = await client.async_connect()

    brand = detect_brand(info.manufacturer, info.model)
    return {
        "manufacturer": info.manufacturer,
        "model": info.model,
        "serial_number": info.serial_number or "",
        "brand": brand,
    }


class NativeReplayCamConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for a single camera / doorbell."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial (manual entry) step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            try:
                info = await validate_input(self.hass, user_input)
            except OnvifAuthError:
                errors["base"] = "invalid_auth"
            except OnvifConnectionError:
                errors["base"] = "cannot_connect"
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Unexpected error during validation")
                errors["base"] = "unknown"
            else:
                await self.async_set_unique_id(
                    info["serial_number"] or user_input[CONF_HOST]
                )
                self._abort_if_unique_id_configured()

                title = user_input.get(CONF_NAME) or info["model"] or user_input[CONF_HOST]
                data = {**user_input, **info}
                return self.async_create_entry(title=title, data=data)

        return self.async_show_form(
            step_id="user", data_schema=_DATA_SCHEMA, errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        entry: ConfigEntry,
    ) -> OptionsFlow:
        """Return the options flow for this entry."""
        return NativeReplayCamOptionsFlow(entry)


_OPTIONS_SCHEMA = vol.Schema(
    {
        vol.Optional(CONF_GO2RTC_URL, default=DEFAULT_GO2RTC_URL): str,
        vol.Optional(CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL): vol.All(
            cv.positive_int, vol.Range(min=5, max=3600)
        ),
        vol.Optional(CONF_STREAM_PROFILE, default=DEFAULT_STREAM_PROFILE): vol.In(
            ["main", "sub"]
        ),
        vol.Optional(CONF_REPLAY_SOURCE, default=DEFAULT_REPLAY_SOURCE): vol.In(
            REPLAY_SOURCES
        ),
        vol.Optional(CONF_RECORDING_DIR): str,
        vol.Optional(CONF_ENABLE_WEBRTC, default=True): cv.boolean,
    }
)


class NativeReplayCamOptionsFlow(OptionsFlow):
    """Handle per-device options."""

    def __init__(self, entry: ConfigEntry) -> None:
        self.entry = entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the options for this device."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                _OPTIONS_SCHEMA, self.entry.options
            ),
        )
