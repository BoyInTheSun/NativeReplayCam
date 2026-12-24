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
import uuid
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

from ..const import BRAND_HIKVISION, STREAM_PROFILE_MAIN, STREAM_PROFILE_SUB
from ..onvif.replay import format_iso8601
from ..onvif.types import Recording
from .base import AuthError, BrandAdapter, BrandAdapterError, TalkError
from .http_digest import digest_response, format_digest, parse_challenges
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

    async def get_snapshot(self) -> bytes:
        """Fetch a JPEG snapshot using ISAPI Digest auth."""
        response = await self._request_isapi("GET", self.get_snapshot_url())
        return await response.read()

    # -- Device / channel discovery (ISAPI) --------------------------------

    async def get_device_type(self) -> str:
        """Return the ISAPI ``deviceType`` (e.g. NVR, IPCamera)."""
        url = f"{self._http_base()}/ISAPI/System/deviceInfo"
        response = await self._request_isapi("GET", url)
        return self._parse_device_type(await response.text())

    async def get_channel_count(self) -> int | None:
        """Return the number of channels exposed by the recorder."""
        url = f"{self._http_base()}/ISAPI/System/deviceInfo"
        response = await self._request_isapi("GET", url)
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
        response = await self._request_isapi("PUT", url)
        if not response.ok:
            raise TalkError(
                f"Failed to start two-way audio on channel {self.channel}"
            )

    async def stop_talk(self) -> None:
        url = (
            f"{self._http_base()}/ISAPI/System/TwoWayAudio/"
            f"channels/{self.channel}/close"
        )
        response = await self._request_isapi("PUT", url)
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
        response = await self._request_isapi(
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

    # -- ISAPI HTTP (Digest) helpers --------------------------------------

    @staticmethod
    def _digest_authorization(
        username: str,
        password: str,
        params: dict[str, str],
        method: str,
        url: str,
        cnonce: str | None = None,
    ) -> str:
        """Build the Digest ``Authorization`` header for an ISAPI request."""
        realm = params.get("realm", "")
        nonce = params.get("nonce", "")
        opaque = params.get("opaque")
        qop_options = [
            option.strip().lower() for option in params.get("qop", "").split(",")
        ]
        use_qop = "auth" in qop_options
        nc = "00000001"
        cnonce = cnonce or uuid.uuid4().hex
        uri = urlparse(url).path or "/"
        response_hash = digest_response(
            username,
            password,
            realm,
            nonce,
            method,
            uri,
            {"nc": nc, "cnonce": cnonce} if use_qop else None,
        )
        fields: list[tuple[str, str, bool]] = [
            ("username", username, False),
            ("realm", realm, False),
            ("nonce", nonce, False),
            ("uri", uri, False),
        ]
        if use_qop:
            fields += [
                ("qop", "auth", True),
                ("nc", nc, True),
                ("cnonce", cnonce, False),
            ]
        fields.append(("response", response_hash, False))
        if opaque is not None:
            fields.append(("opaque", opaque, False))
        return format_digest(fields)

    async def _request_isapi(self, method: str, url: str, **kwargs: Any) -> Any:
        """ISAPI request using HTTP Digest auth (Hikvision rejects Basic).

        Performs the RFC 2617 two-pass flow: the first request gets the
        ``WWW-Authenticate`` challenge, the second carries the computed Digest
        ``Authorization`` header.
        """
        response = await self._request_raw(method, url, **kwargs)
        if response.status != 401:
            if response.status >= 400:
                raise BrandAdapterError(
                    f"Device returned HTTP {response.status} for {url}"
                )
            return response

        challenge = next(
            (
                item
                for item in parse_challenges(
                    response.headers.get("WWW-Authenticate", "")
                )
                if item["scheme"] == "digest"
            ),
            None,
        )
        if challenge is None:
            raise AuthError(f"Device requires unsupported auth for {url}")

        headers = dict(kwargs.get("headers") or {})
        headers["Authorization"] = self._digest_authorization(
            self.username, self.password, challenge["params"], method, url
        )
        kwargs["headers"] = headers
        response = await self._request_raw(method, url, **kwargs)
        if response.status in (401, 403):
            raise AuthError(f"Authentication failed for {self.host}")
        if response.status >= 400:
            raise BrandAdapterError(
                f"Device returned HTTP {response.status} for {url}"
            )
        return response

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
