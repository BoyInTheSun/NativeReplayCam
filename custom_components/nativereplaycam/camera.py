"""Camera platform for NativeReplayCam."""

from __future__ import annotations

from homeassistant.components.camera import (
    STREAM_TYPE_HLS,
    STREAM_TYPE_WEB_RTC,
    Camera,
    CameraEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    ATTR_BRAND,
    ATTR_CHANNEL,
    ATTR_DEVICE_TYPE,
    ATTR_MANUFACTURER,
    ATTR_MODEL,
    ATTR_RECORDING,
    ATTR_SERIAL_NUMBER,
    ATTR_TALKING,
    DOMAIN,
)
from .coordinator import NativeReplayCamCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the camera platform from a config entry."""
    coordinator: NativeReplayCamCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [NativeReplayCamCamera(coordinator, channel) for channel in coordinator.channels]
    )


class NativeReplayCamCamera(Camera, CoordinatorEntity[NativeReplayCamCoordinator]):
    """Camera entity with RTSP/HLS live view and optional WebRTC two-way audio."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_supported_features = CameraEntityFeature.STREAM

    def __init__(self, coordinator: NativeReplayCamCoordinator, channel: int) -> None:
        """Initialize the camera entity for a single channel."""
        self._channel = channel
        super().__init__(coordinator)
        Camera.__init__(self)

        self._attr_unique_id = f"{DOMAIN}_{coordinator.host}_ch{channel}"
        self._attr_device_info = coordinator.device_info

        if len(coordinator.channels) > 1:
            self._attr_translation_key = "camera_channel"
            self._attr_translation_placeholders = {"channel": str(channel)}
        else:
            self._attr_translation_key = "camera"

        self._attr_extra_state_attributes = {
            ATTR_BRAND: coordinator.brand,
            ATTR_DEVICE_TYPE: coordinator.device_type,
            ATTR_MANUFACTURER: coordinator.manufacturer,
            ATTR_MODEL: coordinator.model,
            ATTR_SERIAL_NUMBER: coordinator.serial_number,
            ATTR_CHANNEL: channel,
        }

    @property
    def frontend_stream_type(self) -> str | None:
        """Expose WebRTC when go2rtc is enabled, otherwise HLS."""
        return STREAM_TYPE_WEB_RTC if self.coordinator.enable_webrtc else STREAM_TYPE_HLS

    async def stream_source(self) -> str | None:
        """Return the RTSP URL powering HLS/WebRTC live view."""
        return await self.coordinator.async_get_stream_source(self._channel)

    async def async_camera_image(
        self, width: int | None = None, height: int | None = None
    ) -> bytes | None:
        """Return a JPEG snapshot."""
        return await self.coordinator.async_get_snapshot(self._channel)

    async def async_handle_web_rtc_offer(self, offer_sdp: str) -> str:
        """Proxy a WebRTC offer to go2rtc and return the SDP answer."""
        return await self.coordinator.webrtc.webrtc_offer(
            self.coordinator.webrtc_stream_name(self._channel), offer_sdp
        )

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        """Expose runtime state on the entity."""
        return {
            **self._attr_extra_state_attributes,
            ATTR_RECORDING: self.coordinator._recording_state,  # noqa: SLF001
            ATTR_TALKING: self.coordinator.talking,
        }
