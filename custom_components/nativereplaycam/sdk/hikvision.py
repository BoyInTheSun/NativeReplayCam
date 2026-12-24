"""Hikvision adapter implemented on top of the ISAPI HTTP/RTSP interface.

ISAPI reference:
- live RTSP:    rtsp://<host>:554/Streaming/Channels/<channel>01 (main)
                rtsp://<host>:554/Streaming/Channels/<channel>02 (sub)
- snapshot:     GET  /ISAPI/Streaming/channels/<channel>/picture
- two-way:      PUT  /ISAPI/System/TwoWayAudio/channels/<channel>/open
                PUT  /ISAPI/System/TwoWayAudio/channels/<channel>/close
- recordings:   POST /ISAPI/ContentMgmt/search
                RTSP rtsp://<host>:554/Streaming/tracks/<track_id>?starttime=...&endtime=...
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

from ..const import BRAND_HIKVISION, STREAM_PROFILE_MAIN, STREAM_PROFILE_SUB
from ..onvif.replay import format_iso8601
from ..onvif.types import Recording
from .base import BrandAdapter, TalkError
from .registry import register_adapter

_HIKVISION_MARKERS = ("hikvision", "hik", "ezviz", "萤石")


@register_adapter
class HikvisionAdapter(BrandAdapter):
    """Hikvision / EZVIZ devices via ISAPI."""

    brand = BRAND_HIKVISION

    @classmethod
    def can_handle(cls, manufacturer: str, model: str = "") -> bool:
        haystack = f"{manufacturer} {model}".lower()
        return any(marker in haystack for marker in _HIKVISION_MARKERS)

    def get_stream_url(self, profile: str = STREAM_PROFILE_MAIN) -> str:
        subtype = "01" if profile != STREAM_PROFILE_SUB else "02"
        return f"{self._rtsp_base()}/Streaming/Channels/{self.channel}{subtype}"

    def get_snapshot_url(self) -> str:
        return f"{self._http_base()}/ISAPI/Streaming/channels/{self.channel}/picture"

    # -- Device / channel discovery (ISAPI) --------------------------------

    async def get_device_type(self) -> str:
        """Return the ISAPI ``deviceType`` (e.g. NVR, IPCamera)."""
        url = f"{self._http_base()}/ISAPI/System/deviceInfo"
        response = await self._request("GET", url)
        return self._parse_device_type(await response.text())

    async def get_channel_count(self) -> int | None:
        """Return the number of channels exposed by the recorder."""
        url = f"{self._http_base()}/ISAPI/System/deviceInfo"
        response = await self._request("GET", url)
        return self._parse_channel_number(await response.text())

    @staticmethod
    def _parse_device_type(xml_text: str) -> str:
        """Parse ``<deviceType>`` out of an ISAPI deviceInfo response."""
        match = re.search(r"<deviceType>([^<]+)</deviceType>", xml_text or "")
        return match.group(1).strip() if match else ""

    @staticmethod
    def _parse_channel_number(xml_text: str) -> int | None:
        """Parse ``<channelNumber>`` out of an ISAPI deviceInfo response."""
        match = re.search(r"<channelNumber>(\d+)</channelNumber>", xml_text or "")
        return int(match.group(1)) if match else None

    async def start_talk(self) -> None:
        url = (
            f"{self._http_base()}/ISAPI/System/TwoWayAudio/"
            f"channels/{self.channel}/open"
        )
        response = await self._request("PUT", url)
        if not response.ok:
            raise TalkError(
                f"Failed to start two-way audio on channel {self.channel}"
            )

    async def stop_talk(self) -> None:
        url = (
            f"{self._http_base()}/ISAPI/System/TwoWayAudio/"
            f"channels/{self.channel}/close"
        )
        response = await self._request("PUT", url)
        if not response.ok:
            raise TalkError(
                f"Failed to stop two-way audio on channel {self.channel}"
            )

    async def search_recordings(
        self, start_time: datetime, end_time: datetime
    ) -> list[Recording]:
        """Search on-camera storage using ISAPI ContentMgmt."""
        url = f"{self._http_base()}/ISAPI/ContentMgmt/search"
        body = self._build_search_xml(start_time, end_time)
        response = await self._request(
            "POST",
            url,
            data=body,
            headers={"Content-Type": "application/xml"},
        )
        text = await response.text()
        return self._parse_search_response(text, start_time, end_time)

    def get_replay_url(self, recording: Recording) -> str | None:
        track_id = recording.track_token or recording.recording_token
        if not track_id:
            return None
        start = self._format_replay_time(recording.start_time)
        end = self._format_replay_time(recording.end_time)
        return (
            f"{self._rtsp_base()}/Streaming/tracks/{track_id}"
            f"?starttime={start}&endtime={end}"
        )

    @staticmethod
    def _format_replay_time(value: datetime) -> str:
        """Format a datetime the way the Hikvision playback URL expects."""
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")

    # -- ISAPI payload helpers --------------------------------------------

    def _build_search_xml(self, start_time: datetime, end_time: datetime) -> str:
        """Build the ISAPI CMSearchDescription XML payload."""
        start = format_iso8601(start_time)
        end = format_iso8601(end_time)
        return (
            '<?xml version="1.0" encoding="UTF-8"?>'
            "<CMSearchDescription>"
            "<searchID>00000000-0000-0000-0000-000000000000</searchID>"
            "<trackIDList>"
            f"<trackID>{self.channel}01</trackID>"
            "</trackIDList>"
            f"<timeSpan><startTime>{start}</startTime><endTime>{end}</endTime></timeSpan>"
            "<maxResults>40</maxResults>"
            "<searchResultPostion>0</searchResultPostion>"
            "<metadataList><metadataDescriptor>"
            "//recordType.meta.std-cgi.com/VideoMotion"
            "</metadataDescriptor></metadataList>"
            "</CMSearchDescription>"
        )

    def _parse_search_response(
        self, xml_text: str, start_time: datetime, end_time: datetime
    ) -> list[Recording]:
        """Parse an ISAPI search response into ``Recording`` objects.

        Uses a light regex based parser so the adapter does not hard-depend on
        an XML library at import time. Real deployments with authenticated
        playback should extend this to map ``trackID`` values.
        """
        recordings: list[Recording] = []
        for match in re.finditer(
            r"<startTime>([^<]+)</startTime>.*?<endTime>([^<]+)</endTime>",
            xml_text,
            flags=re.DOTALL,
        ):
            try:
                rec_start = datetime.fromisoformat(
                    match.group(1).replace("Z", "+00:00")
                )
                rec_end = datetime.fromisoformat(
                    match.group(2).replace("Z", "+00:00")
                )
            except ValueError:
                continue
            recordings.append(
                Recording(
                    start_time=rec_start,
                    end_time=rec_end,
                    source=self.brand,
                    track_token=f"{self.channel}01",
                    description="on-camera recording",
                )
            )
        return recordings
