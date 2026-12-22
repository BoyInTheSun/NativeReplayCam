"""Dahua adapter implemented on top of the Dahua HTTP CGI / RTSP interface.

HTTP CGI reference:
- live RTSP:  rtsp://<host>:554/cam/realmonitor?channel=<n>&subtype=0
- snapshot:   GET /cgi-bin/snapshot.cgi?channel=<n>
- two-way:    GET  /cgi-bin/audio.cgi?action=getData&channel=<n>  (listen)
              POST /cgi-bin/audio.cgi?action=postAudio&channel=<n> (talk)
- recordings: GET /cgi-bin/recordFinder.cgi?action=find&name=...&StartTime=...
              RTSP rtsp://<host>:554/cam/playback?channel=<n>&starttime=...
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from ..const import BRAND_DAHUA, STREAM_PROFILE_MAIN, STREAM_PROFILE_SUB
from ..onvif.types import Recording
from .base import BrandAdapter, TalkError
from .registry import register_adapter

_DAHUA_MARKERS = ("dahua", "amcrest", "imou", "乐橙", "大华")


@register_adapter
class DahuaAdapter(BrandAdapter):
    """Dahua / Amcrest / Imou devices via the HTTP CGI API."""

    brand = BRAND_DAHUA

    @classmethod
    def can_handle(cls, manufacturer: str, model: str = "") -> bool:
        haystack = f"{manufacturer} {model}".lower()
        return any(marker in haystack for marker in _DAHUA_MARKERS)

    def get_stream_url(self, profile: str = STREAM_PROFILE_MAIN) -> str:
        subtype = "0" if profile != STREAM_PROFILE_SUB else "1"
        return (
            f"{self._rtsp_base()}/cam/realmonitor"
            f"?channel={self.channel}&subtype={subtype}&unicast=true&proto=Onvif"
        )

    def get_snapshot_url(self) -> str:
        return f"{self._http_base()}/cgi-bin/snapshot.cgi?channel={self.channel}"

    # -- Device / channel discovery (Dahua CGI) ----------------------------

    async def get_device_type(self) -> str:
        """Return the device type reported by magicBox (e.g. NVR, IPC, DVR)."""
        url = f"{self._http_base()}/cgi-bin/magicBox.cgi?action=getDeviceType"
        response = await self._request("GET", url)
        return self._parse_device_type(await response.text())

    async def get_channel_count(self) -> int | None:
        """Return the number of video input channels on the recorder."""
        url = f"{self._http_base()}/cgi-bin/devVideoInput.cgi?action=getCaps"
        response = await self._request("GET", url)
        return self._parse_channel_number(await response.text())

    @staticmethod
    def _parse_device_type(text: str) -> str:
        """Normalise a magicBox device type response (plain text or key=value)."""
        text = (text or "").strip()
        if "=" in text:
            text = text.split("=", 1)[1]
        return text.strip()

    @staticmethod
    def _parse_channel_number(xml_text: str) -> int | None:
        """Parse ``<channelNum>`` out of a devVideoInput getCaps response."""
        match = re.search(r"<channelNum>(\d+)</channelNum>", xml_text or "")
        return int(match.group(1)) if match else None

    async def start_talk(self) -> None:
        # Dahua backchannel audio is usually driven by the WebRTC source
        # (go2rtc). The HTTP "postAudio" endpoint requires an already open
        # session; mark it clearly instead of silently doing nothing.
        url = (
            f"{self._http_base()}/cgi-bin/audio.cgi"
            f"?action=postAudio&httptype=singlepart&channel={self.channel}"
        )
        response = await self._request("POST", url)
        if response.status not in (200, 400):
            raise TalkError(
                f"Failed to start two-way audio on channel {self.channel}"
            )

    async def stop_talk(self) -> None:
        # There is no universal Dahua "stop talk" endpoint; stopping the
        # WebRTC backchannel or closing the RTSP session ends the talk.
        return None

    async def search_recordings(
        self, start_time: datetime, end_time: datetime
    ) -> list[Recording]:
        url = (
            f"{self._http_base()}/cgi-bin/recordFinder.cgi"
            f"?action=find&name=MediaFile&channel={self.channel}"
            f"&StartTime={self._format_query_time(start_time)}"
            f"&EndTime={self._format_query_time(end_time)}"
        )
        response = await self._request("GET", url)
        payload = await response.json(content_type=None)
        return self._parse_search_response(payload)

    def get_replay_url(self, recording: Recording) -> str | None:
        start = self._format_query_time(recording.start_time)
        end = self._format_query_time(recording.end_time)
        return (
            f"{self._rtsp_base()}/cam/playback"
            f"?channel={self.channel}&starttime={start}&endtime={end}"
        )

    # -- Dahua payload helpers --------------------------------------------

    @staticmethod
    def _format_query_time(value: datetime) -> str:
        """Format a datetime the way the Dahua recordFinder expects."""
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.strftime("%Y-%m-%d %H:%M:%S")

    def _parse_search_response(self, payload: Any) -> list[Recording]:
        if not isinstance(payload, dict):
            return []
        recordings: list[Recording] = []
        found = payload.get("found", 0)
        records = payload.get("records") or []
        if found and not records:
            # Some firmwares return `records` directly, others nest it.
            records = payload.get("recordList") or []
        for item in records:
            try:
                start = datetime.strptime(item["StartTime"], "%Y-%m-%d %H:%M:%S")
                end = datetime.strptime(item["EndTime"], "%Y-%m-%d %H:%M:%S")
            except (KeyError, TypeError, ValueError):
                continue
            recordings.append(
                Recording(
                    start_time=start,
                    end_time=end,
                    source=self.brand,
                    description=item.get("FilePath", "on-camera recording"),
                )
            )
        return recordings
