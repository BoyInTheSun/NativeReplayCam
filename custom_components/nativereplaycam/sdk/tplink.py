"""TP-Link (Tapo / Kasa / TL-IPC) camera adapter.

Tapo and TL-IPC cameras expose RTSP once a camera account has been created in
the Tapo app (Tapo app → camera settings → Advanced → Camera Account):

- main stream: rtsp://<user>:<pass>@<host>:554/stream1
- sub stream:  rtsp://<user>:<pass>@<host>:554/stream2

Kasa cameras (KC series) expose RTSP over ONVIF with ``/video1`` (main) and
``/video2`` (sub) instead.

TP-Link cameras do not offer a standalone HTTP JPEG endpoint, so snapshots
fall back to ONVIF. Two-way audio (talk) goes through the vendor protocols
implemented in :mod:`.tplink_talk` (MULTITRANS on port 554 for newer
firmware, streamd on port 8800 for older firmware such as the TL-IPC43AN).
"""

from __future__ import annotations

from ..const import BRAND_TPLINK, STREAM_PROFILE_MAIN, STREAM_PROFILE_SUB
from .base import BrandAdapter, TalkError
from .registry import register_adapter

_TPLINK_MARKERS = ("tp-link", "tplink", "tapo", "kasa", "tl-ipc")
_KASA_MODEL_MARKERS = ("kc", "kasa")


@register_adapter
class TplinkAdapter(BrandAdapter):
    """TP-Link Tapo / Kasa / TL-IPC cameras via RTSP."""

    brand = BRAND_TPLINK

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        self._talk_client = None

    @classmethod
    def can_handle(cls, manufacturer: str, model: str = "") -> bool:
        haystack = f"{manufacturer} {model}".lower()
        return any(marker in haystack for marker in _TPLINK_MARKERS)

    def get_stream_url(self, profile: str = STREAM_PROFILE_MAIN) -> str:
        if self._is_kasa():
            stream = "video1" if profile != STREAM_PROFILE_SUB else "video2"
        else:
            stream = "stream1" if profile != STREAM_PROFILE_SUB else "stream2"
        return f"{self._rtsp_base()}/{stream}"

    def get_snapshot_url(self) -> str:
        raise NotImplementedError(
            "TP-Link snapshots are only available via ONVIF"
        )

    # -- Two-way audio -----------------------------------------------------

    async def start_talk(self) -> None:
        client = self._get_talk_client()
        if client.is_open:
            return
        try:
            await client.open()
        except Exception as exc:  # noqa: BLE001 - normalised to TalkError
            self._talk_client = None
            raise TalkError(
                f"Could not start two-way audio on {self.host}: {exc}"
            ) from exc

    async def stop_talk(self) -> None:
        if self._talk_client is not None:
            await self._talk_client.close()
            self._talk_client = None

    async def send_talk_audio(self, frame: bytes) -> None:
        """Stream one 20 ms (160 byte) A-law frame to the camera speaker."""
        if self._talk_client is None or not self._talk_client.is_open:
            raise TalkError("Two-way audio is not active")
        try:
            await self._talk_client.send_frame(frame)
        except Exception as exc:  # noqa: BLE001 - normalised to TalkError
            raise TalkError(f"Could not stream audio to {self.host}: {exc}") from exc

    def _get_talk_client(self):
        if self._talk_client is None:
            from .tplink_talk import TplinkTalkClient  # local import

            self._talk_client = TplinkTalkClient(
                self.host, self.username, self.password
            )
        return self._talk_client

    def _is_kasa(self) -> bool:
        model = (self.model or "").lower()
        return any(marker in model for marker in _KASA_MODEL_MARKERS)
