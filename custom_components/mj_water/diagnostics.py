"""Diagnostics support for 岷江水务."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import CONF_CONS_NO, DOMAIN

_REDACT = ("mobile", "phone", "idcard", "idnum", "password", "身份证", "手机号")


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    coordinator = hass.data[DOMAIN][entry.entry_id]
    data = coordinator.data or {}
    raw = _redact(data.get("_raw", {}))
    return {
        "cons_no": entry.data.get(CONF_CONS_NO),
        "matched_keys": data.get("_matched", {}),
        "history_count": len(data.get("_history_list") or []),
        "raw": raw,
    }


def _redact(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {
            key: ("**" if any(b in key.lower() for b in _REDACT) else _redact(value))
            for key, value in obj.items()
        }
    if isinstance(obj, list):
        return [_redact(item) for item in obj]
    return obj
