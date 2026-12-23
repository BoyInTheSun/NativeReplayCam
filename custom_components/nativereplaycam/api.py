"""WebSocket API for the NativeReplayCam frontend.

Exposes commands used by the custom Lovelace card:

- ``nativereplaycam/talk_audio``  push one chunk of browser microphone audio
  (16-bit PCM, 8 kHz mono, base64) to the camera speaker.
- ``nativereplaycam/replay_search`` list recording segments in a time window.
- ``nativereplaycam/replay_play`` register a segment with go2rtc and return a
  playable HLS URL.

The pure helpers (``recording_from_dict`` / ``recording_to_dict`` /
``decode_pcm_base64``) are import-safe without Home Assistant so they can be
unit tested. All Home Assistant imports happen inside :func:`async_setup_api`.
"""

from __future__ import annotations

import base64
import binascii
import logging
from datetime import datetime
from typing import Any

from .const import DOMAIN
from .onvif.types import Recording
from .sdk.tplink_talk import alaw_to_frames, pcm16_to_alaw

_LOGGER = logging.getLogger(__name__)

TALK_CHUNK_BYTES = 1600  # 100 ms of 16-bit PCM at 8 kHz (5 frames).

# Track which Home Assistant instances already registered the commands.
_registered: set[int] = set()


def decode_pcm_base64(data: str) -> bytes:
    """Decode a base64 payload into bytes, raising ValueError on bad input."""
    try:
        return base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("data is not valid base64") from exc


def recording_to_dict(recording: Recording) -> dict[str, Any]:
    """Serialize a ``Recording`` for the frontend."""
    return {
        "start_time": recording.start_time.isoformat(),
        "end_time": recording.end_time.isoformat(),
        "source": recording.source,
        "recording_token": recording.recording_token,
        "track_token": recording.track_token,
        "uri": recording.uri,
        "description": recording.description,
        "duration_seconds": recording.duration_seconds,
    }


def recording_from_dict(data: dict[str, Any]) -> Recording:
    """Rebuild a ``Recording`` from a frontend payload."""
    return Recording(
        start_time=datetime.fromisoformat(data["start_time"]),
        end_time=datetime.fromisoformat(data["end_time"]),
        source=data.get("source", ""),
        recording_token=data.get("recording_token", ""),
        track_token=data.get("track_token", ""),
        uri=data.get("uri"),
        description=data.get("description", ""),
        extra=data.get("extra", {}),
    )


async def async_setup_api(hass: Any) -> None:
    """Register the NativeReplayCam WebSocket commands (idempotent)."""
    if id(hass) in _registered:
        return
    _registered.add(id(hass))

    import voluptuous as vol
    from homeassistant.components import websocket_api

    async def _resolve_coordinator(
        hass: Any, connection: Any, msg: dict
    ) -> tuple[Any, int] | None:
        from homeassistant.helpers import entity_registry as er

        registry = er.async_get(hass)
        entry = registry.async_get(msg["entity_id"])
        if entry is None:
            connection.send_error(
                msg["id"], websocket_api.ERR_NOT_FOUND, "unknown entity"
            )
            return None
        coordinator = hass.data.get(DOMAIN, {}).get(entry.config_entry_id)
        if coordinator is None:
            connection.send_error(
                msg["id"],
                websocket_api.ERR_NOT_FOUND,
                "NativeReplayCam is not set up for this entity",
            )
            return None

        channel = msg.get("channel")
        if channel is None:
            state = hass.states.get(msg["entity_id"])
            channel = state.attributes.get("channel", 1) if state else 1
        return coordinator, int(channel)

    async def _ws_talk_audio(hass: Any, connection: Any, msg: dict) -> None:
        resolved = await _resolve_coordinator(hass, connection, msg)
        if resolved is None:
            return
        coordinator, channel = resolved
        try:
            pcm = decode_pcm_base64(msg["data"])
            frames = alaw_to_frames(pcm16_to_alaw(pcm))
            for frame in frames:
                await coordinator.async_send_talk_audio(frame, channel)
        except Exception as exc:  # noqa: BLE001 - reported over the socket
            connection.send_error(
                msg["id"], websocket_api.ERR_UNKNOWN_ERROR, str(exc)
            )
            return
        connection.send_result(msg["id"], {"frames": len(frames)})

    async def _ws_replay_search(hass: Any, connection: Any, msg: dict) -> None:
        resolved = await _resolve_coordinator(hass, connection, msg)
        if resolved is None:
            return
        coordinator, _ = resolved
        try:
            start_time = datetime.fromisoformat(msg["start_time"])
            end_time = datetime.fromisoformat(msg["end_time"])
            recordings = await coordinator.async_search_recordings(
                start_time, end_time
            )
        except Exception as exc:  # noqa: BLE001 - reported over the socket
            connection.send_error(
                msg["id"], websocket_api.ERR_UNKNOWN_ERROR, str(exc)
            )
            return
        connection.send_result(
            msg["id"],
            {"recordings": [recording_to_dict(r) for r in recordings]},
        )

    async def _ws_replay_play(hass: Any, connection: Any, msg: dict) -> None:
        resolved = await _resolve_coordinator(hass, connection, msg)
        if resolved is None:
            return
        coordinator, _ = resolved
        try:
            recording = recording_from_dict(msg["recording"])
            url = await coordinator.async_get_playback_url(recording)
        except Exception as exc:  # noqa: BLE001 - reported over the socket
            connection.send_error(
                msg["id"], websocket_api.ERR_UNKNOWN_ERROR, str(exc)
            )
            return
        connection.send_result(
            msg["id"],
            {
                "url": url,
                "hls_url": coordinator.replay_hls_url(),
                "stream": coordinator.replay_stream_name(),
            },
        )

    websocket_api.async_register_command(
        hass,
        websocket_api.websocket_command(
            {
                vol.Required("type"): "nativereplaycam/talk_audio",
                vol.Required("entity_id"): str,
                vol.Optional("channel"): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=64)
                ),
                vol.Required("data"): str,
            }
        )(websocket_api.async_response(_ws_talk_audio)),
    )

    websocket_api.async_register_command(
        hass,
        websocket_api.websocket_command(
            {
                vol.Required("type"): "nativereplaycam/replay_search",
                vol.Required("entity_id"): str,
                vol.Required("start_time"): str,
                vol.Required("end_time"): str,
            }
        )(websocket_api.async_response(_ws_replay_search)),
    )

    websocket_api.async_register_command(
        hass,
        websocket_api.websocket_command(
            {
                vol.Required("type"): "nativereplaycam/replay_play",
                vol.Required("entity_id"): str,
                vol.Required("recording"): dict,
            }
        )(websocket_api.async_response(_ws_replay_play)),
    )
