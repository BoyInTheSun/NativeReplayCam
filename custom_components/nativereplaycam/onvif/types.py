"""Data models shared by the ONVIF and replay layers."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class DeviceInfo:
    """Identifying information reported by a camera or doorbell."""

    manufacturer: str = ""
    model: str = ""
    firmware_version: str | None = None
    serial_number: str | None = None
    device_type: str = ""
    channel_count: int | None = None


@dataclass(frozen=True)
class StreamProfile:
    """A media profile exposed by an ONVIF device."""

    token: str
    name: str
    uri: str | None = None


@dataclass(frozen=True)
class Recording:
    """A single recording segment available for playback."""

    start_time: datetime
    end_time: datetime
    source: str  # REPLAY_SOURCE_ONVIF or REPLAY_SOURCE_LOCAL
    recording_token: str = ""
    track_token: str = ""
    uri: str | None = None
    description: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def duration_seconds(self) -> float:
        """Return the duration of the recording in seconds."""
        return (self.end_time - self.start_time).total_seconds()
