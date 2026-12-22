"""Generic ONVIF fallback adapter.

Used when the manufacturer does not match any brand specific adapter. It does
not implement brand specific URLs and instead defers to the shared ONVIF
client for stream URIs, snapshots, PTZ and replay.
"""

from __future__ import annotations

from ..const import BRAND_ONVIF, STREAM_PROFILE_MAIN
from .base import BrandAdapter
from .registry import register_adapter


@register_adapter
class OnvifAdapter(BrandAdapter):
    """Generic adapter that defers media to the ONVIF client."""

    brand = BRAND_ONVIF

    def get_stream_url(self, profile: str = STREAM_PROFILE_MAIN) -> str:
        raise NotImplementedError("Use the ONVIF client for stream URIs")

    def get_snapshot_url(self) -> str:
        raise NotImplementedError("Use the ONVIF client for snapshot URIs")
