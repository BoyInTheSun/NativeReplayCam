"""Base class for brand specific SDK adapters."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any

from ..const import BRAND_ONVIF, STREAM_PROFILE_MAIN
from ..onvif.types import Recording

if TYPE_CHECKING:
    import aiohttp

_LOGGER = logging.getLogger(__name__)


class BrandAdapterError(Exception):
    """Base class for brand adapter errors."""


class AuthError(BrandAdapterError):
    """Raised when the device rejects the credentials."""


class TalkError(BrandAdapterError):
    """Raised when two-way audio cannot be started or stopped."""


class BrandAdapter(ABC):
    """Interface every brand adapter must implement.

    Subclasses build brand specific URLs and talk to the device's HTTP API.
    Anything the adapter cannot do raises :class:`NotImplementedError` so the
    rest of the integration can fall back to the generic ONVIF behaviour.
    """

    brand: str = BRAND_ONVIF

    def __init__(
        self,
        host: str,
        port: int,
        username: str,
        password: str,
        channel: int = 1,
        session: aiohttp.ClientSession | None = None,
        manufacturer: str = "",
        model: str = "",
    ) -> None:
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.channel = channel
        self.session = session
        self.manufacturer = manufacturer
        self.model = model

    # -- Detection ---------------------------------------------------------

    @classmethod
    def can_handle(cls, manufacturer: str, model: str = "") -> bool:
        """Return True when this adapter should handle the device."""
        return False

    # -- Media -------------------------------------------------------------

    @abstractmethod
    def get_stream_url(self, profile: str = STREAM_PROFILE_MAIN) -> str:
        """Return an RTSP URL for live view."""

    @abstractmethod
    def get_snapshot_url(self) -> str:
        """Return an HTTP URL that serves a JPEG snapshot."""

    async def get_snapshot(self) -> bytes:
        """Fetch a JPEG snapshot from the device."""
        response = await self._request("GET", self.get_snapshot_url())
        return await response.read()

    # -- Device / channel discovery ----------------------------------------

    async def get_device_type(self) -> str:
        """Return the raw device type reported by the device (NVR, IPC, ...)."""
        return ""

    async def get_channel_count(self) -> int | None:
        """Return the number of camera channels, or None when unknown."""
        return None

    # -- Two-way audio -----------------------------------------------------

    async def start_talk(self) -> None:
        """Start two-way audio (talk back to the camera)."""
        raise NotImplementedError(
            f"{self.brand} adapter does not support two-way audio"
        )

    async def stop_talk(self) -> None:
        """Stop two-way audio."""
        raise NotImplementedError(
            f"{self.brand} adapter does not support two-way audio"
        )

    # -- Recording playback ------------------------------------------------

    async def search_recordings(
        self, start_time: Any, end_time: Any
    ) -> list[Recording]:
        """Return recordings stored on the device for the given window."""
        raise NotImplementedError(
            f"{self.brand} adapter does not support on-camera search"
        )

    def get_replay_url(self, recording: Recording) -> str | None:
        """Return a playback URL for an on-camera recording."""
        raise NotImplementedError(
            f"{self.brand} adapter does not support on-camera playback"
        )

    # -- HTTP helpers ------------------------------------------------------

    async def _request(
        self,
        method: str,
        url: str,
        *,
        auth: bool = True,
        **kwargs: Any,
    ) -> aiohttp.ClientResponse:
        """Perform an HTTP request with optional basic auth."""
        import aiohttp  # local import to keep module import cheap

        if self.session is None:
            raise BrandAdapterError("No aiohttp session was provided")

        if auth:
            kwargs.setdefault("auth", aiohttp.BasicAuth(self.username, self.password))

        try:
            response = await self.session.request(method, url, **kwargs)
        except aiohttp.ClientError as exc:
            raise BrandAdapterError(f"Request to {url} failed: {exc}") from exc

        if response.status == 401:
            raise AuthError(f"Authentication failed for {self.host}")
        if response.status >= 400:
            raise BrandAdapterError(
                f"Device returned HTTP {response.status} for {url}"
            )
        return response

    async def _request_raw(
        self, method: str, url: str, **kwargs: Any
    ) -> aiohttp.ClientResponse:
        """Perform an HTTP request without auth or status checks.

        Used by adapters implementing their own auth flow (e.g. Digest).
        """
        import aiohttp  # local import to keep module import cheap

        if self.session is None:
            raise BrandAdapterError("No aiohttp session was provided")

        try:
            return await self.session.request(method, url, **kwargs)
        except aiohttp.ClientError as exc:
            raise BrandAdapterError(f"Request to {url} failed: {exc}") from exc

    def _http_base(self) -> str:
        """Return the HTTP base URL for the device."""
        return f"http://{self.host}:{self.port}"

    def _rtsp_base(self, rtsp_port: int = 554) -> str:
        """Return an RTSP base URL including embedded credentials."""
        return f"rtsp://{self.username}:{self.password}@{self.host}:{rtsp_port}"
