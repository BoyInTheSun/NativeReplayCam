"""TP-Link (Tapo / Kasa) camera adapter.

Tapo cameras expose RTSP once a camera account has been created in the Tapo
app (Tapo app → camera settings → Advanced → Camera Account):

- main stream: rtsp://<user>:<pass>@<host>:554/stream1
- sub stream:  rtsp://<user>:<pass>@<host>:554/stream2

Kasa cameras (KC series) expose RTSP over ONVIF with ``/video1`` (main) and
``/video2`` (sub) instead.

TP-Link cameras do not offer a standalone HTTP JPEG endpoint or an open
two-way audio API, so snapshots fall back to ONVIF and two-way audio is not
supported through this adapter.
"""

from __future__ import annotations

from ..const import BRAND_TPLINK, STREAM_PROFILE_MAIN, STREAM_PROFILE_SUB
from .base import BrandAdapter
from .registry import register_adapter

_TPLINK_MARKERS = ("tp-link", "tplink", "tapo", "kasa")
_KASA_MODEL_MARKERS = ("kc", "kasa")


@register_adapter
class TplinkAdapter(BrandAdapter):
    """TP-Link Tapo / Kasa cameras via RTSP."""

    brand = BRAND_TPLINK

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

    def _is_kasa(self) -> bool:
        model = (self.model or "").lower()
        return any(marker in model for marker in _KASA_MODEL_MARKERS)
