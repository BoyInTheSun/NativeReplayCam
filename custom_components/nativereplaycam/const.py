"""Constants for the NativeReplayCam integration."""

from __future__ import annotations

from homeassistant.const import Platform

DOMAIN = "nativereplaycam"

# Platforms registered by this integration.
PLATFORMS: list[Platform] = [Platform.CAMERA, Platform.SELECT]

# Config entry data keys (immutable, set at setup time).
CONF_HOST = "host"
CONF_PORT = "port"
CONF_USERNAME = "username"
CONF_PASSWORD = "password"
CONF_CHANNEL = "channel"
CONF_CHANNELS = "channels"
CONF_CHANNEL_COUNT = "channel_count"
CONF_DEVICE_TYPE = "device_type"

# Config entry option keys (user adjustable after setup).
CONF_BRAND = "brand"
CONF_GO2RTC_URL = "go2rtc_url"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_STREAM_PROFILE = "stream_profile"
CONF_REPLAY_SOURCE = "replay_source"
CONF_RECORDING_DIR = "recording_dir"
CONF_ENABLE_WEBRTC = "enable_webrtc"

DEFAULT_PORT = 80
DEFAULT_CHANNEL = 1
DEFAULT_GO2RTC_URL = "http://127.0.0.1:1984"
DEFAULT_SCAN_INTERVAL = 30
DEFAULT_STREAM_PROFILE = "main"
DEFAULT_REPLAY_SOURCE = "auto"

# Brand identifiers. The "auto" value triggers manufacturer based detection.
BRAND_AUTO = "auto"
BRAND_ONVIF = "onvif"
BRAND_HIKVISION = "hikvision"
BRAND_DAHUA = "dahua"
BRAND_TPLINK = "tplink"
BRANDS: tuple[str, ...] = (
    BRAND_AUTO,
    BRAND_ONVIF,
    BRAND_HIKVISION,
    BRAND_DAHUA,
    BRAND_TPLINK,
)

# Stream profile identifiers.
STREAM_PROFILE_MAIN = "main"
STREAM_PROFILE_SUB = "sub"

# Replay source identifiers.
REPLAY_SOURCE_AUTO = "auto"
REPLAY_SOURCE_ONVIF = "onvif"
REPLAY_SOURCE_LOCAL = "local"
REPLAY_SOURCES: tuple[str, ...] = (
    REPLAY_SOURCE_AUTO,
    REPLAY_SOURCE_ONVIF,
    REPLAY_SOURCE_LOCAL,
)

# DataUpdateCoordinator / runtime data keys.
DATA_COORDINATOR = "coordinator"

# Services exposed by this integration.
SERVICE_SNAPSHOT = "snapshot"
SERVICE_PTZ = "ptz"
SERVICE_START_TALK = "start_talk"
SERVICE_STOP_TALK = "stop_talk"
SERVICE_START_REPLAY = "start_replay"
SERVICE_STOP_REPLAY = "stop_replay"

# Service field names.
ATTR_CHANNEL = "channel"
ATTR_DIRECTION = "direction"
ATTR_DISTANCE = "distance"
ATTR_START_TIME = "start_time"
ATTR_END_TIME = "end_time"
ATTR_TRACK_TOKEN = "track_token"

# Extra state attributes exposed on the camera entity.
ATTR_BRAND = "brand"
ATTR_DEVICE_TYPE = "device_type"
ATTR_MANUFACTURER = "manufacturer"
ATTR_MODEL = "model"
ATTR_SERIAL_NUMBER = "serial_number"
ATTR_RECORDING = "recording"
ATTR_TALKING = "talking"
