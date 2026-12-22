"""DataUpdateCoordinator acting as the runtime hub for a configured device."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.core import callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    CONF_BRAND,
    CONF_CHANNEL,
    CONF_ENABLE_WEBRTC,
    CONF_GO2RTC_URL,
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_RECORDING_DIR,
    CONF_REPLAY_SOURCE,
    CONF_SCAN_INTERVAL,
    CONF_STREAM_PROFILE,
    CONF_USERNAME,
    DEFAULT_GO2RTC_URL,
    DEFAULT_REPLAY_SOURCE,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_STREAM_PROFILE,
    DOMAIN,
    REPLAY_SOURCE_AUTO,
    REPLAY_SOURCE_LOCAL,
    REPLAY_SOURCE_ONVIF,
)
from .onvif.client import OnvifClient
from .onvif.types import DeviceInfo as OnvifDeviceInfo
from .onvif.types import Recording
from .replay import LocalReplaySource, OnvifReplaySource, ReplaySource
from .sdk import BrandAdapter, BrandAdapterError, create_adapter, resolve_brand
from .webrtc import Go2RtcClient

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)


class NativeReplayCamCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinates ONVIF, brand SDK, WebRTC and replay for one device."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        data = entry.data
        options = entry.options

        self.host: str = data[CONF_HOST]
        self.port: int = data[CONF_PORT]
        self.username: str = data[CONF_USERNAME]
        self.password: str = data[CONF_PASSWORD]
        self.channel: int = data.get(CONF_CHANNEL, 1)

        self.go2rtc_url: str = options.get(CONF_GO2RTC_URL, DEFAULT_GO2RTC_URL)
        self.stream_profile: str = options.get(
            CONF_STREAM_PROFILE, DEFAULT_STREAM_PROFILE
        )
        self.replay_source: str = options.get(CONF_REPLAY_SOURCE, DEFAULT_REPLAY_SOURCE)
        self.recording_dir: str | None = options.get(CONF_RECORDING_DIR)
        self.enable_webrtc: bool = options.get(CONF_ENABLE_WEBRTC, True)

        self.manufacturer: str = entry.data.get("manufacturer", "")
        self.model: str = entry.data.get("model", "")
        self.serial_number: str = entry.data.get("serial_number", "")

        brand = resolve_brand(
            options.get(CONF_BRAND, "auto"), self.manufacturer, self.model
        )
        self.brand: str = brand

        session = async_get_clientsession(hass)
        self.onvif = OnvifClient(self.host, self.port, self.username, self.password)
        self.adapter: BrandAdapter = create_adapter(
            brand,
            self.host,
            self.port,
            self.username,
            self.password,
            self.channel,
            self.manufacturer,
            self.model,
            session,
        )
        self.webrtc = Go2RtcClient(self.go2rtc_url, session)
        self._replay_sources: dict[str, ReplaySource] = {}

        scan_seconds = options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        scan_interval = timedelta(seconds=max(scan_seconds, 5))

        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{self.host}",
            update_interval=scan_interval,
        )

        self._device_info: DeviceInfo | None = None
        self._recording_state = False
        self._talking = False

    # -- Coordinator lifecycle --------------------------------------------

    async def _async_update_data(self) -> dict[str, Any]:
        """Refresh lightweight device state on an interval."""
        try:
            device_info = await self.onvif.async_connect()
        except Exception as exc:  # noqa: BLE001 - reported as update failure
            raise UpdateFailed(f"Could not refresh {self.host}: {exc}") from exc

        self._device_info = self._build_device_info(device_info)
        return {"online": True, "last_seen": datetime.now().astimezone()}

    async def async_config_entry_first_refresh(self) -> None:
        """Perform the initial refresh and fail with ConfigEntryNotReady."""
        try:
            await self._async_update_data()
        except UpdateFailed as exc:
            raise ConfigEntryNotReady from exc

    async def async_close(self) -> None:
        """Release runtime resources when the entry is unloaded."""
        if self.enable_webrtc:
            with contextlib.suppress(Exception):
                await self.webrtc.remove_stream(self.webrtc_stream_name)

    # -- Entity facing helpers --------------------------------------------

    @callback
    def _build_device_info(self, info: OnvifDeviceInfo) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self.serial_number or self.host)},
            name=f"NativeReplayCam {self.host}",
            manufacturer=info.manufacturer or self.manufacturer,
            model=info.model or self.model,
            sw_version=info.firmware_version,
            serial_number=info.serial_number or self.serial_number,
            configuration_url=f"http://{self.host}:{self.port}",
        )

    @property
    def device_info(self) -> DeviceInfo | None:
        """Return the device info for registry registration."""
        return self._device_info

    @property
    def webrtc_stream_name(self) -> str:
        """Return the go2rtc stream name for this device."""
        return Go2RtcClient.sanitize_name(f"nativereplaycam_{self.host}")

    async def async_get_stream_source(self) -> str | None:
        """Return the RTSP URL used for live view (HLS/WebRTC source)."""
        try:
            uri = self.adapter.get_stream_url(self.stream_profile)
        except NotImplementedError:
            uri = None

        if uri is None:
            uri = await self.onvif.async_get_stream_uri()

        if self.enable_webrtc and uri:
            await self.webrtc.add_stream(self.webrtc_stream_name, uri)
        return uri

    async def async_get_snapshot(self) -> bytes | None:
        """Fetch a JPEG snapshot from the device."""
        try:
            return await self.adapter.get_snapshot()
        except (NotImplementedError, BrandAdapterError):
            snapshot_url = await self.onvif.async_get_snapshot_uri()
            response = await self.adapter._request(  # noqa: SLF001
                "GET", snapshot_url, auth=False
            )
            return await response.read()

    async def async_start_talk(self) -> None:
        await self.adapter.start_talk()
        self._talking = True

    async def async_stop_talk(self) -> None:
        await self.adapter.stop_talk()
        self._talking = False

    @property
    def talking(self) -> bool:
        return self._talking

    # -- Replay ------------------------------------------------------------

    def _get_replay_source(self) -> ReplaySource:
        """Return (and cache) the active replay source."""
        source_key = self.replay_source
        if source_key == REPLAY_SOURCE_AUTO:
            source_key = REPLAY_SOURCE_ONVIF

        if source_key not in self._replay_sources:
            if source_key == REPLAY_SOURCE_LOCAL and self.recording_dir:
                source: ReplaySource = LocalReplaySource(self.recording_dir)
            else:
                source = OnvifReplaySource(self.onvif)
            self._replay_sources[source_key] = source
        return self._replay_sources[source_key]

    async def async_search_recordings(
        self, start_time: datetime, end_time: datetime
    ) -> list[Recording]:
        """Search recordings across the configured sources."""
        recordings = await self._get_replay_source().search(start_time, end_time)
        if not recordings and self.replay_source == REPLAY_SOURCE_AUTO and self.recording_dir:
            local = LocalReplaySource(self.recording_dir)
            recordings = await local.search(start_time, end_time)
        return recordings

    async def async_get_playback_url(self, recording: Recording) -> str:
        """Return a playable URL for a recording, registering it with go2rtc."""
        if recording.source == REPLAY_SOURCE_LOCAL:
            url = LocalReplaySource(self.recording_dir or ".").get_playback_url(
                recording
            )
        else:
            url = await self._get_replay_source().get_playback_url(recording)

        if self.enable_webrtc:
            await self.webrtc.add_stream(
                f"{self.webrtc_stream_name}_replay", url
            )
        return url

    # -- PTZ ---------------------------------------------------------------

    async def async_ptz(
        self, direction: str, distance: float
    ) -> None:
        """Perform a short PTZ nudge in a direction."""
        profile = None
        velocity = self._ptz_velocity(direction, distance)
        await self.onvif.async_ptz_continuous_move(profile, velocity)
        await asyncio.sleep(0.3)
        await self.onvif.async_ptz_stop(profile)

    @staticmethod
    def _ptz_velocity(direction: str, distance: float) -> dict[str, float]:
        directions = {
            "left": {"PanTilt": {"x": -1.0, "y": 0.0}},
            "right": {"PanTilt": {"x": 1.0, "y": 0.0}},
            "up": {"PanTilt": {"x": 0.0, "y": 1.0}},
            "down": {"PanTilt": {"x": 0.0, "y": -1.0}},
            "zoom_in": {"Zoom": {"x": 1.0}},
            "zoom_out": {"Zoom": {"x": -1.0}},
        }
        base = directions.get(direction)
        if base is None:
            raise ValueError(f"Unknown PTZ direction: {direction}")

        velocity: dict[str, Any] = {}
        for axis, vector in base.items():
            scaled = {k: v * distance for k, v in vector.items()}
            velocity[axis] = scaled
        return velocity
