"""Tests for integration constants."""

from custom_components.nativereplaycam import const


def test_domain_and_platforms() -> None:
    assert const.DOMAIN == "nativereplaycam"
    assert const.PLATFORMS == ["camera", "select"]


def test_defaults_are_sane() -> None:
    assert const.DEFAULT_PORT == 80
    assert const.DEFAULT_CHANNEL == 1
    assert const.DEFAULT_SCAN_INTERVAL == 30
    assert const.DEFAULT_REPLAY_SOURCE == "auto"


def test_brand_and_replay_source_constants() -> None:
    assert set(const.BRANDS) == {"auto", "onvif", "hikvision", "dahua", "tplink"}
    assert set(const.REPLAY_SOURCES) == {"auto", "onvif", "local"}


def test_service_names_are_registered() -> None:
    expected = {
        "snapshot",
        "ptz",
        "start_talk",
        "stop_talk",
        "start_replay",
        "stop_replay",
    }
    names = {
        value
        for name, value in vars(const).items()
        if name.startswith("SERVICE_")
    }
    assert expected == names
