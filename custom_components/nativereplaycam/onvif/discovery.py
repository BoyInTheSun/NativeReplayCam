"""ONVIF WS-Discovery helpers.

Discovery is intentionally optional: the UI config flow already accepts a
manual host/port, and WS-Discovery requires UDP multicast which is frequently
blocked on managed networks. This helper can be wired into a future
``async_step_ssdp``/``async_step_dhcp`` flow.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class DiscoveredDevice:
    """A device found via WS-Discovery."""

    address: str
    xaddrs: list[str]
    scopes: list[str] = ()


async def discover(timeout: float = 5.0) -> list[DiscoveredDevice]:
    """Return ONVIF devices visible on the local network.

    Returns an empty list when WS-Discovery is unavailable (package missing or
    multicast blocked) so callers can degrade gracefully.
    """
    try:
        from wsdiscovery import WSDiscovery  # lazy import
    except ImportError:
        _LOGGER.debug("wsdiscovery package not installed, skipping discovery")
        return []

    try:
        wsd = WSDiscovery()
        services = await asyncio.to_thread(wsd.searchServices, timeout=timeout)
        wsd.stop()
    except Exception as exc:  # noqa: BLE001 - discovery must never raise
        _LOGGER.debug("WS-Discovery failed: %s", exc)
        return []

    devices: list[DiscoveredDevice] = []
    for service in services:
        try:
            devices.append(
                DiscoveredDevice(
                    address=service.getXAddrs()[0].split("/")[2].split(":")[0]
                    if service.getXAddrs()
                    else "",
                    xaddrs=list(service.getXAddrs()),
                    scopes=list(service.getScopes()),
                )
            )
        except Exception:  # noqa: BLE001
            continue
    return devices
