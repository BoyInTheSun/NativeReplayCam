"""Brand adapter registry and manufacturer based detection."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..const import BRAND_AUTO, BRAND_ONVIF
from .base import BrandAdapter

if TYPE_CHECKING:
    import aiohttp

# Registry of adapter classes keyed by brand id.
_REGISTRY: dict[str, type[BrandAdapter]] = {}


def register_adapter(adapter_cls: type[BrandAdapter]) -> type[BrandAdapter]:
    """Register a brand adapter class (usable as a decorator)."""
    _REGISTRY[adapter_cls.brand] = adapter_cls
    return adapter_cls


def get_adapter_class(brand: str) -> type[BrandAdapter]:
    """Return the adapter class for a brand, falling back to ONVIF."""
    return _REGISTRY.get(brand, _REGISTRY.get(BRAND_ONVIF, BrandAdapter))


def detect_brand(manufacturer: str, model: str = "") -> str:
    """Return the best matching brand id for a device.

    Manufacturer strings are matched case insensitively. When no adapter
    matches, the generic ONVIF adapter is used.
    """
    manufacturer = (manufacturer or "").strip()
    model = (model or "").strip()

    for brand, adapter_cls in _REGISTRY.items():
        if brand == BRAND_ONVIF:
            continue
        if adapter_cls.can_handle(manufacturer, model):
            return brand
    return BRAND_ONVIF


def resolve_brand(brand: str, manufacturer: str = "", model: str = "") -> str:
    """Resolve ``auto`` (or an unknown brand) to a concrete brand id."""
    if brand and brand != BRAND_AUTO:
        return brand
    return detect_brand(manufacturer, model)


def create_adapter(
    brand: str,
    host: str,
    port: int,
    username: str,
    password: str,
    channel: int = 1,
    manufacturer: str = "",
    model: str = "",
    session: aiohttp.ClientSession | None = None,
) -> BrandAdapter:
    """Create an adapter instance for the resolved brand."""
    resolved = resolve_brand(brand, manufacturer, model)
    adapter_cls = get_adapter_class(resolved)
    return adapter_cls(
        host, port, username, password, channel, session, manufacturer, model
    )


# Import adapters so that ``register_adapter`` decorators run.
from .dahua import DahuaAdapter  # noqa: E402,F401
from .hikvision import HikvisionAdapter  # noqa: E402,F401
from .onvif import OnvifAdapter  # noqa: E402,F401
from .tplink import TplinkAdapter  # noqa: E402,F401
