"""Select platform for NativeReplayCam (replay source selection)."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    CONF_REPLAY_SOURCE,
    DOMAIN,
    REPLAY_SOURCES,
)
from .coordinator import NativeReplayCamCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the select platform from a config entry."""
    coordinator: NativeReplayCamCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([NativeReplayCamReplaySourceSelect(coordinator)])


class NativeReplayCamReplaySourceSelect(
    CoordinatorEntity[NativeReplayCamCoordinator], SelectEntity
):
    """Entity letting the user choose where replays are read from."""

    _attr_has_entity_name = True
    _attr_options: list[str] = list(REPLAY_SOURCES)

    def __init__(self, coordinator: NativeReplayCamCoordinator) -> None:
        """Initialize the select entity."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{DOMAIN}_{coordinator.host}_replay_source"
        self._attr_translation_key = "replay_source_select"
        self._attr_device_info = coordinator.device_info

    @property
    def current_option(self) -> str:
        """Return the currently selected replay source."""
        return self.coordinator.replay_source

    async def async_select_option(self, option: str) -> None:
        """Persist the selected replay source to the entry options."""
        self.coordinator.replay_source = option

        options = dict(self.coordinator.config_entry.options)
        options[CONF_REPLAY_SOURCE] = option
        self.hass.config_entries.async_update_entry(
            self.coordinator.config_entry, options=options
        )
        await self.hass.config_entries.async_reload(
            self.coordinator.config_entry.entry_id
        )
