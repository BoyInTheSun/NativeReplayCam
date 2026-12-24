"""Brand SDK adapters for NativeReplayCam.

Each adapter implements brand specific endpoints on top of the shared ONVIF
client. If a feature is not supported by the adapter (for example two-way
audio on a brand without a known protocol) the relevant method raises
:class:`NotImplementedError`, which callers should degrade gracefully.
"""

from .base import AuthError, BrandAdapter, BrandAdapterError, TalkError
from .registry import (
    create_adapter,
    detect_brand,
    detect_brand_by_port,
    get_adapter_class,
    register_adapter,
    resolve_brand,
)

__all__ = [
    "AuthError",
    "BrandAdapter",
    "BrandAdapterError",
    "TalkError",
    "create_adapter",
    "detect_brand",
    "detect_brand_by_port",
    "get_adapter_class",
    "register_adapter",
    "resolve_brand",
]
