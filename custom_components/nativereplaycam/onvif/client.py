"""Async ONVIF client wrapper.

The heavy ``onvif-zeep-async`` / ``zeep`` imports are performed lazily so that
the rest of the integration (and the unit tests) can run without the native
libraries being installed.
"""

from __future__ import annotations

import contextlib
import logging
from typing import Any

from .types import DeviceInfo, StreamProfile

_LOGGER = logging.getLogger(__name__)

# Default ONVIF stream setup used when requesting an RTSP URI.
_STREAM_SETUP = {
    "Stream": "RTP-Unicast",
    "Transport": {"Protocol": "RTSP"},
}


class OnvifError(Exception):
    """Base class for ONVIF related errors."""


class OnvifConnectionError(OnvifError):
    """Raised when the device cannot be reached."""


class OnvifAuthError(OnvifError):
    """Raised when the device rejects the provided credentials."""


class OnvifClient:
    """Thin async wrapper around ``onvif.ONVIFCamera``.

    Brand agnostic device management: device information, media profiles,
    RTSP stream URIs, snapshots, PTZ and the Replay service.
    """

    def __init__(
        self,
        host: str,
        port: int,
        username: str,
        password: str,
        wsdl_dir: str | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.wsdl_dir = wsdl_dir
        self._camera: Any = None

    async def async_connect(self) -> DeviceInfo:
        """Connect to the device and return its identifying information."""
        camera = None
        try:
            camera = await self._create_camera()
            await camera.update_xaddrs()
            self._camera = camera

            devicemgmt = await camera.create_devicemgmt_service()
            info = await devicemgmt.GetDeviceInformation()
            return DeviceInfo(
                manufacturer=getattr(info, "Manufacturer", "") or "",
                model=getattr(info, "Model", "") or "",
                firmware_version=getattr(info, "FirmwareVersion", None),
                serial_number=getattr(info, "SerialNumber", None),
            )
        except OnvifError:
            await self._close_camera(camera)
            raise
        except Exception as exc:  # noqa: BLE001 - normalize library errors
            await self._close_camera(camera)
            _LOGGER.debug("ONVIF connection failed for %s: %s", self.host, exc)
            raise OnvifConnectionError(f"Could not connect to {self.host}") from exc

    async def async_get_profiles(self) -> list[StreamProfile]:
        """Return the media profiles offered by the device."""
        await self._ensure_connected()
        media = await self._camera.create_media_service()
        profiles = await media.GetProfiles()
        result: list[StreamProfile] = []
        for profile in profiles or []:
            result.append(
                StreamProfile(
                    token=profile.token,
                    name=getattr(profile, "Name", "") or profile.token,
                )
            )
        return result

    async def async_get_profile_token(self, channel: int = 1) -> str:
        """Return the media profile token for a 1-based channel number."""
        profiles = await self.async_get_profiles()
        if not profiles:
            raise OnvifError("The device exposes no media profiles")
        index = max(channel, 1) - 1
        if index >= len(profiles):
            raise OnvifError(f"Channel {channel} has no media profile")
        return profiles[index].token

    async def async_get_stream_uri(
        self, profile_token: str | None = None, channel: int | None = None
    ) -> str:
        """Return an RTSP URI for the given profile token or channel."""
        await self._ensure_connected()
        media = await self._camera.create_media_service()

        if profile_token is None:
            profile_token = await self.async_get_profile_token(channel or 1)

        stream = await media.GetStreamUri(
            {"StreamSetup": _STREAM_SETUP, "ProfileToken": profile_token}
        )
        uri = getattr(stream, "Uri", None)
        if not uri:
            raise OnvifError("The device returned an empty stream URI")
        return uri

    async def async_get_snapshot_uri(
        self, profile_token: str | None = None, channel: int | None = None
    ) -> str:
        """Return a URI that serves a JPEG snapshot."""
        await self._ensure_connected()
        media = await self._camera.create_media_service()

        if profile_token is None:
            profile_token = await self.async_get_profile_token(channel or 1)

        snapshot = await media.GetSnapshotUri({"ProfileToken": profile_token})
        uri = getattr(snapshot, "Uri", None)
        if not uri:
            raise OnvifError("The device returned an empty snapshot URI")
        return uri

    async def async_ptz_continuous_move(
        self,
        profile_token: str | None,
        velocity: dict[str, float],
    ) -> None:
        """Start a continuous PTZ move. ``velocity`` keys: pan/tilt/zoom."""
        await self._ensure_connected()
        ptz = await self._camera.create_ptz_service()
        await ptz.ContinuousMove(
            {"ProfileToken": profile_token, "Velocity": velocity}
        )

    async def async_ptz_stop(self, profile_token: str | None) -> None:
        """Stop any active PTZ move."""
        await self._ensure_connected()
        ptz = await self._camera.create_ptz_service()
        await ptz.Stop(
            {
                "ProfileToken": profile_token,
                "PanTilt": True,
                "Zoom": True,
            }
        )

    # -- Replay service ---------------------------------------------------

    async def async_get_replay_uri(
        self, recording_token: str, track_token: str | None = None
    ) -> str:
        """Return a playback URI for an on-camera recording."""
        await self._ensure_connected()
        replay = await self._camera.create_replay_service()
        request: dict[str, Any] = {"RecordingToken": recording_token}
        if track_token:
            request["TrackToken"] = track_token
        response = await replay.GetReplayUri(request)
        uri = getattr(response, "Uri", None)
        if not uri:
            raise OnvifError("The device returned an empty replay URI")
        return uri

    async def async_get_recording_summary(self) -> list[dict[str, Any]]:
        """Return the list of on-camera recordings."""
        await self._ensure_connected()
        replay = await self._camera.create_replay_service()
        response = await replay.GetRecordingSummary()
        items = getattr(response, "RecordingInformation", None)
        if items is None:
            return []
        return [
            {
                "recording_token": getattr(item, "RecordingToken", ""),
                "earliest": getattr(item, "EarliestRecording", None),
                "latest": getattr(item, "LatestRecording", None),
            }
            for item in items
        ]

    async def close(self) -> None:
        """Close the underlying ONVIF camera transports."""
        camera, self._camera = self._camera, None
        await self._close_camera(camera)

    @staticmethod
    async def _close_camera(camera: Any) -> None:
        """Close an ``ONVIFCamera``, releasing its aiohttp transports."""
        if camera is None:
            return
        with contextlib.suppress(Exception):
            await camera.close()

    async def _ensure_connected(self) -> None:
        if self._camera is None:
            await self.async_connect()

    async def _create_camera(self) -> Any:
        try:
            from onvif import ONVIFCamera  # lazy import
        except ImportError as exc:  # pragma: no cover
            raise OnvifError(
                "The 'onvif-zeep-async' package is not installed"
            ) from exc

        kwargs: dict[str, Any] = {}
        if self.wsdl_dir:
            kwargs["wsdl_dir"] = self.wsdl_dir
        return ONVIFCamera(
            self.host, self.port, self.username, self.password, **kwargs
        )
