"""Tests for replay helpers and the local recording source."""

from __future__ import annotations

import asyncio
import os
from datetime import UTC, datetime, timedelta

from custom_components.nativereplaycam.onvif.replay import (
    build_recording,
    format_iso8601,
    time_window,
    to_utc,
)
from custom_components.nativereplaycam.onvif.types import Recording
from custom_components.nativereplaycam.replay.local import LocalReplaySource


def test_to_utc_handles_naive_datetimes() -> None:
    naive = datetime(2024, 1, 1, 12, 0, 0)
    assert to_utc(naive).tzinfo is not None
    assert to_utc(naive).hour == 12


def test_format_iso8601_uses_z_suffix() -> None:
    value = datetime(2024, 1, 1, 12, 0, 0, tzinfo=UTC)
    assert format_iso8601(value) == "2024-01-01T12:00:00Z"


def test_time_window_defaults() -> None:
    end = datetime(2024, 1, 1, 12, 0, 0, tzinfo=UTC)
    start, result_end = time_window(None, end)
    assert result_end == end
    assert end - start == timedelta(hours=1)


def test_build_recording_normalises_timestamps() -> None:
    rec = build_recording(
        start=datetime(2024, 1, 1, 8, 0, 0),
        end=datetime(2024, 1, 1, 9, 0, 0),
        recording_token="rec-1",
    )
    assert rec.recording_token == "rec-1"
    assert rec.start_time.tzinfo is not None
    assert rec.end_time.tzinfo is not None


def test_recording_duration() -> None:
    rec = Recording(
        start_time=datetime(2024, 1, 1, 8, 0, 0, tzinfo=UTC),
        end_time=datetime(2024, 1, 1, 8, 0, 30, tzinfo=UTC),
        source="onvif",
    )
    assert rec.duration_seconds == 30


def test_local_replay_source_filters_by_mtime(tmp_path) -> None:
    now = datetime(2024, 1, 1, 12, 0, 0, tzinfo=UTC)

    in_window = tmp_path / "clip_a.mp4"
    in_window.write_bytes(b"data")
    too_old = tmp_path / "clip_b.mp4"
    too_old.write_bytes(b"data")
    not_video = tmp_path / "notes.txt"
    not_video.write_bytes(b"data")

    os.utime(in_window, (now.timestamp(), now.timestamp()))
    os.utime(too_old, ((now - timedelta(days=2)).timestamp(), (now - timedelta(days=2)).timestamp()))

    source = LocalReplaySource(str(tmp_path))
    results = asyncio.run(
        source.search(now - timedelta(hours=1), now + timedelta(hours=1))
    )

    names = {rec.description for rec in results}
    assert names == {"clip_a.mp4"}


def test_local_replay_source_returns_file_uri(tmp_path) -> None:
    source = LocalReplaySource(str(tmp_path))
    recording = Recording(
        start_time=datetime(2024, 1, 1, tzinfo=UTC),
        end_time=datetime(2024, 1, 1, tzinfo=UTC),
        source="local",
        uri="file:///tmp/clip.mp4",
    )
    assert source.get_playback_url(recording) == "file:///tmp/clip.mp4"
