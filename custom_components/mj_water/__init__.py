"""The 岷江水务 (Minjiang Water) integration."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    CONF_BASE_URL,
    CONF_BUSY_TOKEN,
    CONF_CONS_NO,
    CONF_COOKIE,
    CONF_MOBILE,
    CONF_PASSWORD,
    CONF_PRIVATE_KEY,
    CONF_SCAN_INTERVAL,
    CONF_SECRET,
    CONF_TOKEN,
    DEFAULT_BASE_URL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)
from .coordinator import MjWaterDataCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Minjiang Water from a config entry."""
    hass.data.setdefault(DOMAIN, {})

    data = entry.data
    config: dict[str, Any] = {
        "session": async_get_clientsession(hass),
        "base_url": data.get(CONF_BASE_URL, DEFAULT_BASE_URL),
        "auth_mode": data.get("auth_mode", "password"),
        CONF_CONS_NO: data[CONF_CONS_NO],
        "scan_interval": _resolve_interval(entry),
    }
    # Copy through any present credential fields (password or token mode).
    for key in (
        CONF_MOBILE,
        CONF_PASSWORD,
        CONF_TOKEN,
        CONF_SECRET,
        CONF_PRIVATE_KEY,
        CONF_BUSY_TOKEN,
        CONF_COOKIE,
    ):
        if data.get(key):
            config[key] = data[key]

    coordinator = MjWaterDataCoordinator(hass, config)
    await coordinator.async_config_entry_first_refresh()

    hass.data[DOMAIN][entry.entry_id] = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return unload_ok


def _resolve_interval(entry: ConfigEntry) -> int:
    return entry.options.get(
        CONF_SCAN_INTERVAL,
        entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
    )


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """React to options updates (e.g. new scan interval)."""
    coordinator: MjWaterDataCoordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator.update_interval = timedelta(minutes=_resolve_interval(entry))
    await coordinator.async_request_refresh()
