"""Service handlers for NativeReplayCam."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er

from .const import (
    ATTR_CHANNEL,
    ATTR_DIRECTION,
    ATTR_DISTANCE,
    ATTR_END_TIME,
    ATTR_START_TIME,
    DOMAIN,
    SERVICE_PTZ,
    SERVICE_SNAPSHOT,
    SERVICE_START_REPLAY,
    SERVICE_START_TALK,
    SERVICE_STOP_REPLAY,
    SERVICE_STOP_TALK,
)
from .coordinator import NativeReplayCamCoordinator

_ENTITY_SCHEMA = {
    vol.Required(ATTR_ENTITY_ID): cv.comp_entity_ids,
    vol.Optional(ATTR_CHANNEL): vol.All(cv.positive_int, vol.Range(min=1, max=64)),
}

_SERVICE_SCHEMAS: dict[str, vol.Schema] = {
    SERVICE_SNAPSHOT: vol.Schema(
        {
            **_ENTITY_SCHEMA,
            vol.Optional("file_path"): str,
        }
    ),
    SERVICE_PTZ: vol.Schema(
        {
            **_ENTITY_SCHEMA,
            vol.Required(ATTR_DIRECTION): vol.In(
                ["left", "right", "up", "down", "zoom_in", "zoom_out"]
            ),
            vol.Optional(ATTR_DISTANCE, default=0.5): vol.All(
                cv.positive_float, vol.Range(min=0.01, max=1.0)
            ),
        }
    ),
    SERVICE_START_TALK: vol.Schema(_ENTITY_SCHEMA),
    SERVICE_STOP_TALK: vol.Schema(_ENTITY_SCHEMA),
    SERVICE_START_REPLAY: vol.Schema(
        {
            **_ENTITY_SCHEMA,
            vol.Optional(ATTR_START_TIME): cv.datetime,
            vol.Optional(ATTR_END_TIME): cv.datetime,
        }
    ),
    SERVICE_STOP_REPLAY: vol.Schema(_ENTITY_SCHEMA),
}


def _resolve_target(
    hass: HomeAssistant, call: ServiceCall
) -> tuple[NativeReplayCamCoordinator, int]:
    """Resolve the coordinator and channel for the entity in a service call."""
    entity_id = call.data[ATTR_ENTITY_ID]
    registry = er.async_get(hass)
    entry = registry.async_get(entity_id)
    if entry is None:
        raise HomeAssistantError(f"{entity_id} is not a known entity")

    coordinator = hass.data.get(DOMAIN, {}).get(entry.config_entry_id)
    if coordinator is None:
        raise HomeAssistantError("NativeReplayCam is not set up for this entity")

    channel = call.data.get(ATTR_CHANNEL)
    if channel is None:
        state = hass.states.get(entity_id)
        channel = state.attributes.get(ATTR_CHANNEL, 1) if state else 1
    return coordinator, int(channel)


async def _handle_snapshot(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    coordinator, channel = _resolve_target(hass, call)
    image = await coordinator.async_get_snapshot(channel)
    if not image:
        raise HomeAssistantError("Could not capture a snapshot")

    file_path = call.data.get("file_path") or (
        Path(coordinator.recording_dir)
        / f"snapshot_{coordinator.host}_ch{channel}.jpg"
        if coordinator.recording_dir
        else None
    )
    if not file_path:
        raise HomeAssistantError("No file_path and no recording_dir configured")

    path = Path(file_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    await hass.async_add_executor_job(path.write_bytes, image)
    return {"file_path": str(path)}


async def _handle_ptz(hass: HomeAssistant, call: ServiceCall) -> None:
    coordinator, channel = _resolve_target(hass, call)
    await coordinator.async_ptz(
        call.data[ATTR_DIRECTION], call.data.get(ATTR_DISTANCE, 0.5), channel
    )


async def _handle_start_talk(hass: HomeAssistant, call: ServiceCall) -> None:
    coordinator, channel = _resolve_target(hass, call)
    await coordinator.async_start_talk(channel)


async def _handle_stop_talk(hass: HomeAssistant, call: ServiceCall) -> None:
    coordinator, channel = _resolve_target(hass, call)
    await coordinator.async_stop_talk(channel)


async def _handle_start_replay(
    hass: HomeAssistant, call: ServiceCall
) -> dict[str, Any]:
    coordinator, _ = _resolve_target(hass, call)
    from .onvif.replay import time_window

    start_time: datetime | None = call.data.get(ATTR_START_TIME)
    end_time: datetime | None = call.data.get(ATTR_END_TIME)
    start, end = time_window(start_time, end_time)

    recordings = await coordinator.async_search_recordings(start, end)
    if not recordings:
        raise HomeAssistantError("No recordings found for the requested window")

    recording = recordings[0]
    playback_url = await coordinator.async_get_playback_url(recording)
    coordinator._recording_state = True  # noqa: SLF001
    return {
        "playback_url": playback_url,
        "recording_count": len(recordings),
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
    }


async def _handle_stop_replay(hass: HomeAssistant, call: ServiceCall) -> None:
    coordinator, _ = _resolve_target(hass, call)
    coordinator._recording_state = False  # noqa: SLF001


_HANDLERS: dict[str, Any] = {
    SERVICE_SNAPSHOT: _handle_snapshot,
    SERVICE_PTZ: _handle_ptz,
    SERVICE_START_TALK: _handle_start_talk,
    SERVICE_STOP_TALK: _handle_stop_talk,
    SERVICE_START_REPLAY: _handle_start_replay,
    SERVICE_STOP_REPLAY: _handle_stop_replay,
}


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register NativeReplayCam services."""
    for name, handler in _HANDLERS.items():
        supports_response = (
            SupportsResponse.OPTIONAL
            if name in (SERVICE_SNAPSHOT, SERVICE_START_REPLAY)
            else None
        )
        hass.services.async_register(
            DOMAIN,
            name,
            handler,
            schema=_SERVICE_SCHEMAS[name],
            supports_response=supports_response,
        )


@callback
def async_unload_services(hass: HomeAssistant) -> None:
    """Unregister NativeReplayCam services."""
    for name in _HANDLERS:
        hass.services.async_remove(DOMAIN, name)
