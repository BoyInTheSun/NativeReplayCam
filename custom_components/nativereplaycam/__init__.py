"""NativeReplayCam - multi-brand camera & doorbell integration.

Provides:
- ONVIF based device management and control (works across brands)
- Brand specific SDK adapters (Hikvision ISAPI, Dahua HTTP API)
- Live view via RTSP and WebRTC (go2rtc)
- Two-way audio via brand SDK and WebRTC backchannel
- Recording playback via ONVIF Replay and local files / NVR

Imports from ``homeassistant`` are kept inside functions where practical so the
module stays cheap to import and unit-testable without a full Home Assistant
installation.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

import homeassistant.helpers.config_validation as cv

from .const import DOMAIN, PLATFORMS

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

_LOGGER = logging.getLogger(__name__)


async def async_setup(hass: HomeAssistant, config: dict[str, Any]) -> bool:
    """Set up the integration. YAML configuration is not supported."""
    from .api import async_setup_api
    from .frontend import async_register_frontend

    async_register_frontend(hass)
    await async_setup_api(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up NativeReplayCam from a config entry."""
    from .coordinator import NativeReplayCamCoordinator
    from .services import async_setup_services

    coordinator = NativeReplayCamCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    async_setup_services(hass)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(async_update_options))
    return True


async def async_update_options(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Handle options update by reloading the config entry."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    from .services import async_unload_services

    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

    coordinator = hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    if coordinator is not None:
        await coordinator.async_close()

    async_unload_services(hass)
    return unload_ok
