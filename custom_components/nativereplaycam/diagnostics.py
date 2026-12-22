"""Diagnostics support for NativeReplayCam (used by the diagnostics download)."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry, with secrets redacted."""
    coordinator = hass.data[DOMAIN][entry.entry_id]

    return {
        "host": coordinator.host,
        "port": coordinator.port,
        "channel": coordinator.channel,
        "channels": coordinator.channels,
        "channel_count": coordinator.channel_count,
        "device_type": coordinator.device_type,
        "username": coordinator.username,
        "brand": coordinator.brand,
        "manufacturer": coordinator.manufacturer,
        "model": coordinator.model,
        "stream_profile": coordinator.stream_profile,
        "replay_source": coordinator.replay_source,
        "recording_dir": coordinator.recording_dir,
        "go2rtc_url": coordinator.go2rtc_url,
        "enable_webrtc": coordinator.enable_webrtc,
        # Never include passwords or stream URLs with embedded credentials.
    }
