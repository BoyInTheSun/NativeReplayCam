"""Serve the NativeReplayCam custom card frontend.

Registers the ``frontend/`` directory as a static path so the Lovelace card
JavaScript can be loaded as a module resource:

    /nativereplaycam/nativereplaycam-card.js

Users add that URL once as a Lovelace resource (or configure it in the card
editor). The registration is idempotent and safe to call on every setup.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

_URL_PATH = "/nativereplaycam"

# Track which Home Assistant instances have already registered the path so we
# do not register twice when multiple config entries load the integration.
_registered: set[int] = set()


def async_register_frontend(hass: Any) -> None:
    """Register the static path serving the custom card (idempotent)."""
    key = id(hass)
    if key in _registered:
        return

    directory = str(Path(__file__).parent / "frontend")
    hass.http.register_static_path(_URL_PATH, directory, cache_headers=False)
    _registered.add(key)
