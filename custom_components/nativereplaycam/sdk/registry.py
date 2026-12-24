"""Brand adapter registry and manufacturer based detection."""

from __future__ import annotations

import asyncio
import contextlib
from typing import TYPE_CHECKING

from ..const import BRAND_AUTO, BRAND_DAHUA, BRAND_HIKVISION, BRAND_ONVIF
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


# SDK ports probed when ONVIF gives no manufacturer hint.
_PORT_BRANDS: tuple[tuple[str, int], ...] = (
    (BRAND_HIKVISION, 8000),
    (BRAND_DAHUA, 37777),
)


async def _port_open(host: str, port: int, timeout: float) -> bool:
    """Return True when a TCP connection to ``host:port`` can be opened."""
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port), timeout
        )
    except (TimeoutError, OSError):
        return False
    writer.close()
    with contextlib.suppress(Exception):
        await writer.wait_closed()
    return True


async def detect_brand_by_port(host: str, timeout: float = 2.0) -> str:
    """Detect a brand by probing its SDK port (8000=Hikvision, 37777=Dahua).

    Used as a fallback when ONVIF cannot be reached or reports no recognisable
    manufacturer. Ports can be reassigned, so treat the result as a hint.
    """
    for brand, port in _PORT_BRANDS:
        if await _port_open(host, port, timeout):
            return brand
    return BRAND_ONVIF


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
