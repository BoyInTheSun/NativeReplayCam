"""Async client for the go2rtc REST API.

go2rtc (https://github.com/AlexxIT/go2rtc) is the de-facto standard for
low-latency WebRTC live view in Home Assistant and supports two-way audio
through the WebRTC backchannel. This client registers our RTSP sources and
proxies WebRTC offers/answers for the camera entity.

Endpoints used (go2rtc 1.8+):
- GET  /api/streams
- POST /api/streams?src=<name>&url=<url>
- PUT  /api/streams?src=<name>&url=<url>
- DELETE /api/streams?src=<name>
- POST /api/webrtc?src=<name>   (body: SDP offer, returns SDP answer)
"""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import aiohttp

_LOGGER = logging.getLogger(__name__)

# go2rtc expects a plain SDP body; it is NOT JSON.
_SDP_CONTENT_TYPE = "application/sdp"


class Go2RtcError(Exception):
    """Raised when the go2rtc API cannot be reached or rejects a request."""


class Go2RtcClient:
    """Thin async wrapper around the go2rtc REST API."""

    def __init__(
        self,
        base_url: str,
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.session = session

    # -- Pure helpers (unit testable without a session) --------------------

    @staticmethod
    def sanitize_name(name: str) -> str:
        """Return a go2rtc-safe stream name for an entity id or host."""
        return re.sub(r"[^a-zA-Z0-9._-]+", "_", name).strip("_") or "camera"

    def stream_api_url(self, name: str) -> str:
        """Return the stream management endpoint for a named stream."""
        return f"{self.base_url}/api/streams?src={name}"

    def webrtc_url(self, name: str) -> str:
        """Return the WebRTC offer/answer endpoint for a named stream."""
        return f"{self.base_url}/api/webrtc?src={name}"

    # -- Stream management -------------------------------------------------

    async def add_stream(self, name: str, url: str) -> None:
        """Register (or replace) an RTSP source under a stream name."""
        response = await self._request(
            "POST", self.stream_api_url(name), params={"url": url}
        )
        if response.status >= 400:
            raise Go2RtcError(
                f"go2rtc failed to add stream {name}: HTTP {response.status}"
            )

    async def update_stream(self, name: str, url: str) -> None:
        """Update the source of an existing stream."""
        response = await self._request(
            "PUT", self.stream_api_url(name), params={"url": url}
        )
        if response.status >= 400:
            raise Go2RtcError(
                f"go2rtc failed to update stream {name}: HTTP {response.status}"
            )

    async def remove_stream(self, name: str) -> None:
        """Remove a stream by name."""
        response = await self._request("DELETE", self.stream_api_url(name))
        if response.status >= 400 and response.status != 404:
            raise Go2RtcError(
                f"go2rtc failed to remove stream {name}: HTTP {response.status}"
            )

    async def list_streams(self) -> dict[str, list[str]]:
        """Return the currently registered streams mapped to their sources."""
        response = await self._request("GET", f"{self.base_url}/api/streams")
        data = await response.json()
        return data.get("streams", {}) if isinstance(data, dict) else {}

    # -- WebRTC signalling -------------------------------------------------

    async def webrtc_offer(self, name: str, offer_sdp: str) -> str:
        """Exchange a WebRTC offer for an SDP answer.

        Returns the SDP answer from go2rtc that should be handed back to the
        browser through Home Assistant's ``async_handle_web_rtc_offer`` hook.
        """
        response = await self._request(
            "POST",
            self.webrtc_url(name),
            data=offer_sdp,
            headers={"Content-Type": _SDP_CONTENT_TYPE},
        )
        if response.status >= 400:
            raise Go2RtcError(
                f"go2rtc rejected WebRTC offer for {name}: HTTP {response.status}"
            )
        return await response.text()

    # -- Internal ----------------------------------------------------------

    async def _request(
        self, method: str, url: str, **kwargs: object
    ) -> aiohttp.ClientResponse:
        import aiohttp  # local import to keep module import cheap

        if self.session is None:
            raise Go2RtcError("No aiohttp session was provided")

        try:
            return await self.session.request(method, url, **kwargs)
        except aiohttp.ClientError as exc:
            raise Go2RtcError(f"go2rtc request to {url} failed: {exc}") from exc
