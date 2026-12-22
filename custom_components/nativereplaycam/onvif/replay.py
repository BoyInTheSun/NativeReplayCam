"""ONVIF Replay helpers.

Pure helper functions live here so they can be unit tested without a live
camera. The service calls themselves live on :class:`OnvifClient`.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from ..const import REPLAY_SOURCE_ONVIF
from .types import Recording


def to_utc(value: datetime) -> datetime:
    """Normalise a datetime to an aware UTC datetime."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def format_iso8601(value: datetime) -> str:
    """Format a datetime as UTC ISO 8601 with the ``Z`` suffix (no offset)."""
    return to_utc(value).strftime("%Y-%m-%dT%H:%M:%SZ")


def time_window(start: datetime, end: datetime) -> tuple[datetime, datetime]:
    """Return a (start, end) window with sane defaults.

    If ``end`` is missing the window extends ``lookback`` into the past from
    now. Used by the service layer to validate user input.
    """
    now = datetime.now(UTC)
    end = to_utc(end) if end else now
    if start is None:
        start = end - timedelta(hours=1)
    return to_utc(start), end


def build_recording(
    start: datetime,
    end: datetime,
    recording_token: str = "",
    track_token: str = "",
    uri: str | None = None,
    description: str = "",
) -> Recording:
    """Build an ONVIF ``Recording`` object with normalised timestamps."""
    return Recording(
        start_time=to_utc(start),
        end_time=to_utc(end),
        source=REPLAY_SOURCE_ONVIF,
        recording_token=recording_token,
        track_token=track_token,
        uri=uri,
        description=description,
    )
