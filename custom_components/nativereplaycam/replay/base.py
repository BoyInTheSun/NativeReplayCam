"""Base class for recording playback sources."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime

from ..onvif.types import Recording


class ReplaySourceError(Exception):
    """Raised when a recording cannot be found or played back."""


class ReplaySource(ABC):
    """Interface implemented by every playback source."""

    source: str = ""

    @abstractmethod
    async def search(self, start_time: datetime, end_time: datetime) -> list[Recording]:
        """Return recordings overlapping the given time window."""

    def get_playback_url(self, recording: Recording) -> str:
        """Return a URL that can be streamed for playback.

        The URL is usually handed to go2rtc so the browser can play it through
        WebRTC/HLS. Sources that cannot produce a URL raise
        :class:`NotImplementedError`.
        """
        if recording.uri:
            return recording.uri
        raise NotImplementedError(
            f"{self.source} source cannot produce a playback URL"
        )

    async def stop(self) -> None:
        """Stop any active playback. Defaults to a no-op."""
        return None
