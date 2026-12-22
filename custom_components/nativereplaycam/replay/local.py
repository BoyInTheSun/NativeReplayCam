"""Local recording playback by scanning a directory (NVR export, NAS, etc.)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from ..const import REPLAY_SOURCE_LOCAL
from ..onvif.replay import to_utc
from ..onvif.types import Recording
from .base import ReplaySource

_VIDEO_EXTENSIONS = (".mp4", ".ts", ".mkv", ".mov", ".avi", ".flv")


class LocalReplaySource(ReplaySource):
    """Playback source that lists recordings from a local directory.

    Files are matched by modification time against the requested window. The
    resulting ``file://`` URLs can be streamed directly by go2rtc.
    """

    source = REPLAY_SOURCE_LOCAL

    def __init__(self, directory: str) -> None:
        self.directory = Path(directory)

    async def search(self, start_time: datetime, end_time: datetime) -> list[Recording]:
        start = to_utc(start_time)
        end = to_utc(end_time)
        recordings: list[Recording] = []

        for path in sorted(self.directory.glob("*")):
            if not path.is_file() or path.suffix.lower() not in _VIDEO_EXTENSIONS:
                continue
            mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)
            if start <= mtime <= end:
                recordings.append(
                    Recording(
                        start_time=mtime,
                        end_time=mtime,
                        source=REPLAY_SOURCE_LOCAL,
                        uri=path.resolve().as_uri(),
                        description=path.name,
                    )
                )
        return recordings

    def get_playback_url(self, recording: Recording) -> str:
        if recording.uri:
            return recording.uri
        return super().get_playback_url(recording)
