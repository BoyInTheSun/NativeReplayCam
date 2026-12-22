"""Tests for the go2rtc client URL and name helpers."""

from custom_components.nativereplaycam.webrtc import Go2RtcClient


def test_sanitize_name() -> None:
    assert Go2RtcClient.sanitize_name("192.168.1.10") == "192.168.1.10"
    assert Go2RtcClient.sanitize_name("camera front door") == "camera_front_door"
    assert Go2RtcClient.sanitize_name("") == "camera"


def test_stream_api_url() -> None:
    client = Go2RtcClient("http://127.0.0.1:1984")
    assert (
        client.stream_api_url("cam1")
        == "http://127.0.0.1:1984/api/streams?src=cam1"
    )


def test_base_url_trailing_slash_is_normalised() -> None:
    client = Go2RtcClient("http://127.0.0.1:1984/")
    assert (
        client.webrtc_url("cam1")
        == "http://127.0.0.1:1984/api/webrtc?src=cam1"
    )
