"""Tests for brand detection and adapter URL building."""

import asyncio
from datetime import UTC, datetime

from custom_components.nativereplaycam.const import (
    BRAND_AUTO,
    BRAND_DAHUA,
    BRAND_HIKVISION,
    BRAND_ONVIF,
    BRAND_TPLINK,
)
from custom_components.nativereplaycam.onvif.types import Recording
from custom_components.nativereplaycam.sdk import (
    create_adapter,
    detect_brand,
    resolve_brand,
)
from custom_components.nativereplaycam.sdk import registry as sdk_registry
from custom_components.nativereplaycam.sdk.dahua import DahuaAdapter
from custom_components.nativereplaycam.sdk.hikvision import HikvisionAdapter
from custom_components.nativereplaycam.sdk.onvif import OnvifAdapter
from custom_components.nativereplaycam.sdk.tplink import TplinkAdapter


def test_detect_hikvision_manufacturer() -> None:
    assert detect_brand("HIKVISION") == BRAND_HIKVISION
    assert detect_brand("Hangzhou Hikvision Digital Technology") == BRAND_HIKVISION


def test_detect_dahua_manufacturer() -> None:
    assert detect_brand("Dahua Technology") == BRAND_DAHUA
    assert detect_brand("Amcrest") == BRAND_DAHUA


def test_detect_tplink_manufacturer() -> None:
    assert detect_brand("TP-Link") == BRAND_TPLINK
    assert detect_brand("TP-LINK Systems Inc.", "Tapo C100") == BRAND_TPLINK
    assert detect_brand("TP-Link", "Kasa KC410S") == BRAND_TPLINK
    assert detect_brand("TP-LINK Technologies", "TL-IPC43AN-4") == BRAND_TPLINK
    assert detect_brand("", "TL-IPC43AN") == BRAND_TPLINK


def test_detect_unknown_falls_back_to_onvif() -> None:
    assert detect_brand("Acme Camera Co") == BRAND_ONVIF
    assert detect_brand("") == BRAND_ONVIF


def test_resolve_auto_uses_detection() -> None:
    assert resolve_brand(BRAND_AUTO, "HIKVISION", "DS-2CD") == BRAND_HIKVISION
    assert resolve_brand(BRAND_AUTO, "Somebody", "") == BRAND_ONVIF


def test_resolve_explicit_brand_is_kept() -> None:
    assert resolve_brand(BRAND_DAHUA, "HIKVISION", "") == BRAND_DAHUA


def test_create_adapter_returns_brand_adapter() -> None:
    adapter = create_adapter(
        BRAND_HIKVISION, "192.168.1.10", 80, "admin", "pass", channel=2
    )
    assert isinstance(adapter, HikvisionAdapter)
    assert adapter.channel == 2


def test_create_adapter_falls_back_to_onvif_adapter() -> None:
    adapter = create_adapter(BRAND_ONVIF, "192.168.1.99", 80, "admin", "pass")
    assert isinstance(adapter, OnvifAdapter)


def test_hikvision_stream_url() -> None:
    adapter = HikvisionAdapter("192.168.1.10", 80, "admin", "pass", channel=1)
    assert (
        adapter.get_stream_url("main")
        == "rtsp://admin:pass@192.168.1.10:554/Streaming/Channels/101"
    )
    assert adapter.get_stream_url("sub").endswith("/Streaming/Channels/102")


def test_hikvision_snapshot_url() -> None:
    adapter = HikvisionAdapter("192.168.1.10", 80, "admin", "pass")
    assert (
        adapter.get_snapshot_url()
        == "http://192.168.1.10:80/ISAPI/Streaming/channels/1/picture"
    )


def test_dahua_stream_and_snapshot_url() -> None:
    adapter = DahuaAdapter("192.168.1.11", 80, "admin", "pass", channel=1)
    assert adapter.get_stream_url("main").startswith(
        "rtsp://admin:pass@192.168.1.11:554/cam/realmonitor"
    )
    assert adapter.get_stream_url("main") == (
        "rtsp://admin:pass@192.168.1.11:554/cam/realmonitor?channel=1&subtype=0"
    )
    assert "subtype=1" in adapter.get_stream_url("sub")
    assert (
        adapter.get_snapshot_url()
        == "http://192.168.1.11:80/cgi-bin/snapshot.cgi?channel=1"
    )


def test_hikvision_replay_url_includes_time_window() -> None:
    adapter = HikvisionAdapter("192.168.1.10", 80, "admin", "pass", channel=1)
    recording = Recording(
        start_time=datetime(2026, 1, 1, 8, 0, tzinfo=UTC),
        end_time=datetime(2026, 1, 1, 9, 0, tzinfo=UTC),
        source="hikvision",
        track_token="101",
    )
    assert adapter.get_replay_url(recording) == (
        "rtsp://admin:pass@192.168.1.10:554/Streaming/tracks/101"
        "?starttime=20260101T080000Z&endtime=20260101T090000Z"
    )


def test_detect_brand_by_port(monkeypatch) -> None:
    async def hikvision_only(host: str, port: int, timeout: float) -> bool:
        return port == 8000

    monkeypatch.setattr(sdk_registry, "_port_open", hikvision_only)
    assert asyncio.run(sdk_registry.detect_brand_by_port("192.168.1.10")) == BRAND_HIKVISION

    async def dahua_only(host: str, port: int, timeout: float) -> bool:
        return port == 37777

    monkeypatch.setattr(sdk_registry, "_port_open", dahua_only)
    assert asyncio.run(sdk_registry.detect_brand_by_port("192.168.1.10")) == BRAND_DAHUA

    async def none_open(host: str, port: int, timeout: float) -> bool:
        return False

    monkeypatch.setattr(sdk_registry, "_port_open", none_open)
    assert asyncio.run(sdk_registry.detect_brand_by_port("192.168.1.10")) == BRAND_ONVIF


def test_hikvision_digest_authorization() -> None:
    # RFC 2617 example: the response hash matches the known vector.
    header = HikvisionAdapter._digest_authorization(
        "Mufasa",
        "Circle Of Life",
        {
            "realm": "testrealm@host.com",
            "nonce": "dcd98b7102dd2f0e8b11d0f600bfb0c093",
            "qop": "auth",
        },
        "GET",
        "http://host/dir/index.html",
        cnonce="0a4f113b",
    )
    assert header == (
        'Digest username="Mufasa", realm="testrealm@host.com", '
        'nonce="dcd98b7102dd2f0e8b11d0f600bfb0c093", uri="/dir/index.html", '
        'qop=auth, nc=00000001, cnonce="0a4f113b", '
        'response="6629fae49393a05397450978507c4ef1"'
    )


def test_tplink_tapo_stream_urls() -> None:
    adapter = TplinkAdapter(
        "192.168.1.20", 80, "admin", "pass", channel=1, model="Tapo C100"
    )
    assert adapter.get_stream_url("main") == (
        "rtsp://admin:pass@192.168.1.20:554/stream1"
    )
    assert adapter.get_stream_url("sub") == (
        "rtsp://admin:pass@192.168.1.20:554/stream2"
    )


def test_tplink_kasa_stream_urls() -> None:
    adapter = TplinkAdapter(
        "192.168.1.21", 80, "admin", "pass", channel=1, model="Kasa KC410S"
    )
    assert adapter.get_stream_url("main").endswith("/video1")
    assert adapter.get_stream_url("sub").endswith("/video2")


def test_tplink_tl_ipc_stream_urls() -> None:
    adapter = TplinkAdapter(
        "192.168.1.22", 80, "admin", "pass", channel=1, model="TL-IPC43AN"
    )
    assert adapter.get_stream_url("main").endswith("192.168.1.22:554/stream1")
    assert adapter.get_stream_url("sub").endswith("192.168.1.22:554/stream2")


def test_hikvision_nvr_device_type_and_channel_count() -> None:
    xml = (
        "<DeviceInfo>"
        "<deviceType>NVR</deviceType>"
        "<channelNumber>8</channelNumber>"
        "</DeviceInfo>"
    )
    assert HikvisionAdapter._parse_device_type(xml) == "NVR"
    assert HikvisionAdapter._parse_channel_number(xml) == 8


def test_dahua_nvr_device_type_and_channel_count() -> None:
    assert DahuaAdapter._parse_device_type("NVR") == "NVR"
    assert DahuaAdapter._parse_device_type("type=NVR") == "NVR"
    assert DahuaAdapter._parse_channel_number("<channelNum>4</channelNum>") == 4


def test_hikvision_nvr_channel_stream_url() -> None:
    adapter = HikvisionAdapter("192.168.1.10", 80, "admin", "pass", channel=3)
    assert adapter.get_stream_url("main").endswith("/Streaming/Channels/301")


def test_dahua_nvr_channel_stream_url() -> None:
    adapter = DahuaAdapter("192.168.1.11", 80, "admin", "pass", channel=3)
    assert "channel=3" in adapter.get_stream_url("main")
    assert "channel=3" in adapter.get_snapshot_url()
