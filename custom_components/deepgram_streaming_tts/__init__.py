"""Deepgram Streaming TTS: transcribes while the person speaks."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_API_KEY, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.typing import ConfigType

from .api import DeepgramAccount
from .const import DOMAIN
from .history import SIGNAL, History, async_erase
from .panel import async_add_panel, async_remove_panel, async_setup_page

PLATFORMS = [Platform.STT]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up what does not depend on the config entry."""
    await async_setup_page(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up the integration from a config entry."""
    account = DeepgramAccount(hass, entry.data[CONF_API_KEY])
    history = History(hass, entry, account)
    await history.async_load()
    entry.runtime_data = history
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await async_add_panel(hass, entry)
    history.async_update_costs()
    async_dispatcher_send(hass, SIGNAL, {})  # a page left open reads all again
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    if entry.disabled_by:
        async_remove_panel(hass)
    # Otherwise it stays: without it, a reload would send away who is looking at it
    await entry.runtime_data.async_close()
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Delete the page and the history together with the config entry."""
    async_remove_panel(hass)
    await async_erase(hass)
