"""Config flow for NativeReplayCam."""

from __future__ import annotations

import contextlib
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
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    BRAND_ONVIF,
    CONF_CHANNEL,
    CONF_CHANNELS,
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
from .onvif.client import (
    OnvifAuthError,
    OnvifClient,
    OnvifConnectionError,
    OnvifError,
)
from .sdk import (
    BrandAdapterError,
    create_adapter,
    detect_brand,
    detect_brand_by_port,
)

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
    """Validate user input by connecting to the device.

    Returns identifying information used for the title, unique id, brand
    auto-detection and multi-channel (NVR) discovery. ONVIF is tried first;
    when it cannot be reached the brand is guessed from its SDK port so that
    devices without ONVIF (or with ONVIF disabled) can still be added.
    """
    client = OnvifClient(
        host=user_input[CONF_HOST],
        port=user_input[CONF_PORT],
        username=user_input[CONF_USERNAME],
        password=user_input[CONF_PASSWORD],
    )

    info = None
    onvif_error = None
    try:
        info = await client.async_connect()
    except OnvifAuthError:
        raise
    except OnvifError as exc:
        onvif_error = exc

    manufacturer = info.manufacturer if info else ""
    model = info.model if info else ""

    brand = detect_brand(manufacturer, model)
    if brand == BRAND_ONVIF:
        brand = await detect_brand_by_port(user_input[CONF_HOST])

    # ONVIF unreachable and no port fingerprint matched -> report the error.
    if info is None and brand == BRAND_ONVIF:
        raise OnvifConnectionError(
            f"Could not connect to {user_input[CONF_HOST]}"
        ) from onvif_error

    session = async_get_clientsession(hass)
    adapter = create_adapter(
        brand,
        user_input[CONF_HOST],
        user_input[CONF_PORT],
        user_input[CONF_USERNAME],
        user_input[CONF_PASSWORD],
        1,
        manufacturer,
        model,
        session,
    )

    device_type = ""
    with contextlib.suppress(NotImplementedError, BrandAdapterError):
        device_type = await adapter.get_device_type() or ""

    channel_count = 1
    with contextlib.suppress(NotImplementedError, BrandAdapterError):
        count = await adapter.get_channel_count()
        if count:
            channel_count = int(count)

    return {
        "manufacturer": manufacturer,
        "model": model,
        "serial_number": (info.serial_number or "") if info else "",
        "brand": brand,
        "device_type": device_type,
        "channel_count": channel_count,
    }


def _channels_schema(channel_count: int) -> vol.Schema:
    """Build a multi-select schema for choosing recorder channels."""
    options = [
        selector.SelectOptionDict(value=str(i), label=f"Channel {i}")
        for i in range(1, channel_count + 1)
    ]
    default = [str(i) for i in range(1, channel_count + 1)]
    return vol.Schema(
        {
            vol.Required(CONF_CHANNELS, default=default): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=options,
                    multiple=True,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            )
        }
    )


class NativeReplayCamConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for a single camera / doorbell or recorder."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialise pending flow state."""
        self._user_input: dict[str, Any] | None = None
        self._info: dict[str, Any] | None = None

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
                self._user_input = user_input
                self._info = info
                await self.async_set_unique_id(
                    info["serial_number"] or user_input[CONF_HOST]
                )
                self._abort_if_unique_id_configured()

                if info.get("channel_count", 1) > 1:
                    return await self.async_step_channels()

                channel = user_input.get(CONF_CHANNEL, DEFAULT_CHANNEL)
                return self._create_entry(user_input, info, [channel])

        return self.async_show_form(
            step_id="user", data_schema=_DATA_SCHEMA, errors=errors
        )

    async def async_step_channels(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Let the user pick which recorder channels to expose."""
        info = self._info or {}
        channel_count = info.get("channel_count", 1)

        if user_input is not None:
            channels = sorted(int(value) for value in user_input[CONF_CHANNELS])
            return self._create_entry(self._user_input or {}, info, channels)

        return self.async_show_form(
            step_id="channels", data_schema=_channels_schema(channel_count)
        )

    def _create_entry(
        self,
        user_input: dict[str, Any],
        info: dict[str, Any],
        channels: list[int],
    ) -> ConfigFlowResult:
        """Create the config entry with the resolved channel list."""
        title = user_input.get(CONF_NAME) or info["model"] or user_input[CONF_HOST]
        data = {**user_input, **info, CONF_CHANNELS: channels}
        data.pop(CONF_NAME, None)
        data.pop(CONF_CHANNEL, None)
        return self.async_create_entry(title=title, data=data)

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
