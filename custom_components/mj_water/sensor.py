"""Sensor platform for the Minjiang Water integration."""

from __future__ import annotations

import json
import logging
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_CONS_NO, DOMAIN
from .coordinator import MjWaterDataCoordinator, to_number

_LOGGER = logging.getLogger(__name__)

# field -> (translation_key, device_class, unit, state_class)
NUMERIC_SENSORS: dict[str, tuple[str, SensorDeviceClass | None, str | None, str | None]] = {
    "balance": ("balance", SensorDeviceClass.MONETARY, "CNY", SensorStateClass.MEASUREMENT),
    "pres_balance": ("pres_balance", SensorDeviceClass.MONETARY, "CNY", SensorStateClass.MEASUREMENT),
    "owe": ("owe", SensorDeviceClass.MONETARY, "CNY", SensorStateClass.MEASUREMENT),
    "period_fee": ("period_fee", SensorDeviceClass.MONETARY, "CNY", SensorStateClass.MEASUREMENT),
    "sewage_fee": ("sewage_fee", SensorDeviceClass.MONETARY, "CNY", SensorStateClass.MEASUREMENT),
    "period_usage": ("period_usage", SensorDeviceClass.WATER, UnitOfVolume.CUBIC_METERS, SensorStateClass.MEASUREMENT),
    "last_reading": ("last_reading", SensorDeviceClass.WATER, UnitOfVolume.CUBIC_METERS, SensorStateClass.TOTAL_INCREASING),
    "paid_amount": ("paid_amount", SensorDeviceClass.MONETARY, "CNY", SensorStateClass.MEASUREMENT),
    "history_count": ("history_count", None, None, SensorStateClass.MEASUREMENT),
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: MjWaterDataCoordinator = hass.data[DOMAIN][entry.entry_id]
    cons_no = entry.data[CONF_CONS_NO]

    entities: list[SensorEntity] = []
    for field, (key, dev_class, unit, state_class) in NUMERIC_SENSORS.items():
        entities.append(
            MjWaterNumericSensor(coordinator, cons_no, field, key, dev_class, unit, state_class)
        )
    entities.append(MjWaterTextSensor(coordinator, cons_no, "user_name", "user_name"))
    entities.append(MjWaterTextSensor(coordinator, cons_no, "address", "address"))
    entities.append(MjWaterTextSensor(coordinator, cons_no, "period_month", "period_month"))
    entities.append(MjWaterDebugSensor(coordinator, cons_no))

    async_add_entities(entities)


class MjWaterBaseEntity(CoordinatorEntity[MjWaterDataCoordinator], SensorEntity):
    """Base that is both a coordinator entity and a sensor entity.

    ``SensorEntity`` must be in the MRO, otherwise Home Assistant treats these
    as plain entities and never calls ``native_value`` (states stay unknown).
    """

    _attr_has_entity_name = True

    def __init__(self, coordinator: MjWaterDataCoordinator, cons_no: str, key: str) -> None:
        super().__init__(coordinator)
        self._key = key
        self._attr_unique_id = f"mj_water_{cons_no}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, cons_no)},
            name=f"岷江水务 {cons_no}",
            manufacturer="岷江水务",
            model="微网厅",
            entry_type=None,
        )


class MjWaterNumericSensor(MjWaterBaseEntity):
    """A numeric sensor resolved from the tolerant field mapping."""

    def __init__(self, coordinator, cons_no, source_field, key, dev_class, unit, state_class):
        super().__init__(coordinator, cons_no, key)
        self._source_field = source_field
        self._attr_device_class = dev_class
        self._attr_native_unit_of_measurement = unit
        self._attr_state_class = state_class
        self._attr_translation_key = key

    @property
    def native_value(self) -> float | None:
        data = self.coordinator.data or {}
        if self._source_field == "paid_amount":
            return _last_paid(data.get("_history_list") or [])
        if self._source_field == "history_count":
            return float(len(data.get("_history_list") or []))
        return to_number(data.get(self._source_field))


class MjWaterTextSensor(MjWaterBaseEntity):
    """A text sensor for non-numeric descriptive fields."""

    _attr_icon = "mdi:account"

    def __init__(self, coordinator, cons_no, source_field, key):
        super().__init__(coordinator, cons_no, key)
        self._source_field = source_field
        self._attr_translation_key = key

    @property
    def native_value(self) -> str | None:
        value = (self.coordinator.data or {}).get(self._source_field)
        if value in (None, "", {}, []):
            return None
        return str(value)

    @property
    def available(self) -> bool:
        return bool(self.coordinator.data) and (
            self.coordinator.data.get(self._source_field) not in (None, "", {}, [])
        )


class MjWaterDebugSensor(MjWaterBaseEntity):
    """Debug sensor: state shows which candidate keys matched, attributes carry raw JSON."""

    _attr_translation_key = "debug"
    _attr_icon = "mdi:bug"

    def __init__(self, coordinator, cons_no):
        super().__init__(coordinator, cons_no, "debug")

    @property
    def native_value(self) -> str:
        matched = (self.coordinator.data or {}).get("_matched", {})
        unresolved = [f for f, k in matched.items() if not k]
        if unresolved:
            return "未匹配: " + ",".join(unresolved)
        return "全部字段已匹配"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data or {}
        raw = data.get("_raw", {})
        trimmed = _truncate(json.dumps(raw, ensure_ascii=False), 3500)
        usage = [
            {"month": r.get("ym"), "usage": r.get("gasAmount"), "reading": r.get("thisNum")}
            for r in (data.get("_usage_history") or [])
        ]
        return {
            "matched_keys": data.get("_matched", {}),
            "history_count": len(data.get("_history_list") or []),
            "usage_history": usage,
            "raw_json": trimmed,
        }


# ---------------------------------------------------------------------- helpers
def _last_paid(history: list[dict[str, Any]]) -> float | None:
    for record in history:
        for cand in (
            "paymentAmount", "paymentamount", "buyGasMoney", "amount",
            "payamount", "fee", "money", "je", "金额", "缴费金额", "实收",
        ):
            value = record.get(cand)
            if value is None:
                value = record.get(cand.lower())
            number = to_number(value)
            if number is not None:
                return number
    return None


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + "…(truncated)"
