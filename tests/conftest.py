"""Shared pytest fixtures for NativeReplayCam unit tests.

The pure modules under ``custom_components/nativereplaycam`` are testable
without a full Home Assistant installation. The only Home Assistant symbol
they import at module scope is ``homeassistant.const.Platform``, which we
provide here as a minimal stand-in.
"""

from __future__ import annotations

import enum
import sys
import types
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


class Platform(enum.StrEnum):
    """Minimal stand-in for ``homeassistant.const.Platform``."""

    CAMERA = "camera"
    SELECT = "select"
    SWITCH = "switch"
    SENSOR = "sensor"
    BINARY_SENSOR = "binary_sensor"
    NUMBER = "number"
    BUTTON = "button"


def _install_fake_homeassistant() -> None:
    """Install a minimal ``homeassistant`` package into sys.modules."""
    homeassistant_mod = types.ModuleType("homeassistant")
    homeassistant_mod.__path__ = []  # mark as a (namespace) package

    const_mod = types.ModuleType("homeassistant.const")
    const_mod.Platform = Platform

    helpers_mod = types.ModuleType("homeassistant.helpers")
    helpers_mod.__path__ = []

    cv_mod = types.ModuleType("homeassistant.helpers.config_validation")

    def config_entry_only_config_schema(domain=None):
        return {}

    cv_mod.config_entry_only_config_schema = config_entry_only_config_schema

    helpers_mod.config_validation = cv_mod
    homeassistant_mod.const = const_mod
    homeassistant_mod.helpers = helpers_mod

    sys.modules["homeassistant"] = homeassistant_mod
    sys.modules["homeassistant.const"] = const_mod
    sys.modules["homeassistant.helpers"] = helpers_mod
    sys.modules["homeassistant.helpers.config_validation"] = cv_mod


_install_fake_homeassistant()
