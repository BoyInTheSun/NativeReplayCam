"""Tests for the WebSocket API pure helpers."""

import base64
from datetime import UTC, datetime

import pytest

from custom_components.nativereplaycam.api import (
    decode_pcm_base64,
    recording_from_dict,
    recording_to_dict,
)
from custom_components.nativereplaycam.onvif.types import Recording


def test_decode_pcm_base64_roundtrip() -> None:
    data = b"\x00\x01\x02\xfe\xff"
    assert decode_pcm_base64(base64.b64encode(data).decode()) == data


def test_decode_pcm_base64_rejects_invalid() -> None:
    with pytest.raises(ValueError):
        decode_pcm_base64("not valid base64 !!")


def test_recording_roundtrip() -> None:
    recording = Recording(
        start_time=datetime(2026, 1, 1, 8, 0, tzinfo=UTC),
        end_time=datetime(2026, 1, 1, 9, 0, tzinfo=UTC),
        source="onvif",
        recording_token="token-1",
        track_token="track-1",
        uri=None,
        description="on-camera recording",
    )
    data = recording_to_dict(recording)
    assert data["recording_token"] == "token-1"
    assert data["track_token"] == "track-1"
    assert data["duration_seconds"] == 3600

    rebuilt = recording_from_dict(data)
    assert rebuilt.recording_token == "token-1"
    assert rebuilt.track_token == "track-1"
    assert rebuilt.description == "on-camera recording"
    assert rebuilt.start_time == recording.start_time
    assert rebuilt.end_time == recording.end_time
    assert rebuilt.uri is None


def test_recording_from_dict_uses_defaults() -> None:
    rebuilt = recording_from_dict(
        {
            "start_time": "2026-01-01T00:00:00+00:00",
            "end_time": "2026-01-01T01:00:00+00:00",
        }
    )
    assert rebuilt.source == ""
    assert rebuilt.recording_token == ""
    assert rebuilt.track_token == ""
    assert rebuilt.description == ""
