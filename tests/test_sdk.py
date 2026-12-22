"""Tests for brand detection and adapter URL building."""

from custom_components.nativereplaycam.const import (
    BRAND_AUTO,
    BRAND_DAHUA,
    BRAND_HIKVISION,
    BRAND_ONVIF,
)
from custom_components.nativereplaycam.sdk import (
    create_adapter,
    detect_brand,
    resolve_brand,
)
from custom_components.nativereplaycam.sdk.dahua import DahuaAdapter
from custom_components.nativereplaycam.sdk.hikvision import HikvisionAdapter


def test_detect_hikvision_manufacturer() -> None:
    assert detect_brand("HIKVISION") == BRAND_HIKVISION
    assert detect_brand("Hangzhou Hikvision Digital Technology") == BRAND_HIKVISION


def test_detect_dahua_manufacturer() -> None:
    assert detect_brand("Dahua Technology") == BRAND_DAHUA
    assert detect_brand("Amcrest") == BRAND_DAHUA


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
    assert "subtype=0" in adapter.get_stream_url("main")
    assert "subtype=1" in adapter.get_stream_url("sub")
    assert (
        adapter.get_snapshot_url()
        == "http://192.168.1.11:80/cgi-bin/snapshot.cgi?channel=1"
    )
