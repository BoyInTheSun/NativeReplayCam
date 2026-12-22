"""On-camera recording playback via the ONVIF Replay service."""

from __future__ import annotations

from datetime import datetime

from ..const import REPLAY_SOURCE_ONVIF
from ..onvif.client import OnvifClient
from ..onvif.replay import build_recording
from ..onvif.types import Recording
from .base import ReplaySource, ReplaySourceError


class OnvifReplaySource(ReplaySource):
    """Playback source that reads recordings from the device's own storage."""

    source = REPLAY_SOURCE_ONVIF

    def __init__(self, client: OnvifClient) -> None:
        self._client = client

    async def search(self, start_time: datetime, end_time: datetime) -> list[Recording]:
        summaries = await self._client.async_get_recording_summary()
        if not summaries:
            return []

        # ONVIF RecordingSummary gives the full recording span, not per-segment
        # boundaries. Clamp the summary to the requested window and expose it
        # as a single playable segment. Devices exposing SearchRecordings can
        # refine this in a future iteration.
        recordings: list[Recording] = []
        for summary in summaries:
            token = summary.get("recording_token") or ""
            if not token:
                continue
            earliest = summary.get("earliest")
            latest = summary.get("latest")
            if earliest is None or latest is None:
                continue
            try:
                segment_start = max(start_time, earliest)
                segment_end = min(end_time, latest)
            except TypeError as exc:
                raise ReplaySourceError(
                    "Device returned unparseable recording timestamps"
                ) from exc
            if segment_end <= segment_start:
                continue
            recordings.append(
                build_recording(
                    start=segment_start,
                    end=segment_end,
                    recording_token=token,
                    description="on-camera recording",
                )
            )
        return recordings

    async def get_playback_url(self, recording: Recording) -> str:
        return await self._client.async_get_replay_uri(
            recording.recording_token, recording.track_token or None
        )
