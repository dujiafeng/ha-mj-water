"""Data update coordinator for the Minjiang Water integration.

Field names below were captured from a live 岷江水务 account:

* ``/micro/bill/accountInfo`` -> ``userName`` / ``gasAddress`` / ``presBalance``
* ``/micro/bill/arrearage``   -> ``balance`` / ``qfje`` / ``allFee`` and
  ``oweFeeRecordList`` (per-period bills, each with ``ny``/``byyl``/``bysf``/
  ``byys``/``bywsclf``/``bywyj``).
* ``/waterApi/fee/paymentInfoList`` -> payment history
  (``paymentDateD`` / ``paymentAmount`` / ``feeClass`` / ``yearMonth``).

Parsing stays tolerant: if a name changes upstream, ``FIELD_CANDIDATES`` still
helps the debug sensor surface it.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import MjWaterApiClient, MjWaterError
from .const import CONF_CONS_NO, DOMAIN

_LOGGER = logging.getLogger(__name__)

# Fallback candidate keys (case-insensitive) used only if the primary field name
# is missing. Adjust via the debug sensor's raw_json when the API changes.
FIELD_CANDIDATES: dict[str, list[str]] = {
    "balance": ["balance", "presbalance"],
    "owe": ["qfje", "allfee", "arrears"],
    "period_usage": ["byyl"],
    "period_fee": ["byys", "bysf"],
    "last_reading": ["lastnum", "thisrdnum"],
    "user_name": ["username", "consname"],
    "address": ["gasaddress", "address", "yhdz"],
}


class MjWaterDataCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Poll the water account and expose a normalized snapshot."""

    def __init__(self, hass: HomeAssistant, config: dict[str, Any]) -> None:
        self.api = MjWaterApiClient(
            session=config["session"],
            base_url=config["base_url"],
            cons_no=config[CONF_CONS_NO],
            auth_mode=config.get("auth_mode", "password"),
            mobile=config.get("mobile", ""),
            password=config.get("password", ""),
            token=config.get("token"),
            busy_token=config.get("busy_token"),
            cookie=config.get("cookie"),
        )
        self.cons_no = config[CONF_CONS_NO]
        interval = int(config.get("scan_interval", 180))
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(minutes=interval),
        )

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            account = await self.api.get_account_info()
            arrearage = await self.api.get_arrearage()
            payments = await self.api.get_payment_list()
            readings = await self.api.get_meter_readings()
        except MjWaterError as err:
            raise UpdateFailed(f"岷江水务接口错误: {err}") from err
        except Exception as err:  # noqa: BLE001
            raise UpdateFailed(f"更新失败: {err}") from err

        ar = arrearage if isinstance(arrearage, dict) else {}
        acc = account if isinstance(account, dict) else {}
        records = _owe_records(ar)
        latest_bill = records[-1] if records else {}  # only present when unpaid
        month_rows = _month_readings(readings)  # per-period meter readings
        latest_read = month_rows[-1] if month_rows else {}

        snapshot: dict[str, Any] = {}
        matched: dict[str, str | None] = {}

        # --- balance / arrears ---
        snapshot["balance"] = _pick(ar, ["balance"], fallback=acc.get("presBalance"))
        matched["balance"] = "balance" if ar.get("balance") is not None else "presBalance"
        snapshot["pres_balance"] = acc.get("presBalance")
        snapshot["owe"] = _pick(ar, ["qfje", "allFee"])
        matched["owe"] = "qfje" if ar.get("qfje") is not None else "allFee"
        snapshot["sewage_fee"] = ar.get("zwsclf")

        # --- current period usage & fee ---
        # Usage/reading prefer the meter history (always available, even when
        # nothing is owed); fee prefers the unpaid bill record when present.
        snapshot["period_usage"] = _pick(latest_read, ["gasAmount"]) or _pick(
            latest_bill, ["byyl"]
        )
        snapshot["period_fee"] = _pick(latest_bill, ["byys", "bysf"])
        snapshot["period_month"] = latest_read.get("ym") or latest_bill.get("ny")
        matched["period_usage"] = (
            "gasAmount" if latest_read.get("gasAmount") is not None
            else ("byyl" if latest_bill.get("byyl") is not None else None)
        )
        matched["period_fee"] = "byys" if latest_bill.get("byys") is not None else None

        # --- meter reading ---
        snapshot["last_reading"] = _pick(latest_read, ["thisNum"]) or _pick(
            ar, ["lastNum", "thisRdNum"]
        )
        matched["last_reading"] = (
            "thisNum" if latest_read.get("thisNum") is not None else "thisRdNum"
        )

        # --- identity ---
        snapshot["user_name"] = acc.get("userName") or ar.get("yhmc")
        snapshot["address"] = acc.get("gasAddress") or ar.get("yhdz")
        matched["user_name"] = "userName" if acc.get("userName") else None
        matched["address"] = "gasAddress" if acc.get("gasAddress") else None

        # --- history lists ---
        snapshot["_history_list"] = _as_records(payments)
        snapshot["_owe_records"] = records
        snapshot["_usage_history"] = month_rows

        # --- 12-month aggregates ---
        snapshot["usage_12m_total"] = _sum_field(month_rows, "gasAmount")
        snapshot["paid_12m_total"] = _sum_field(snapshot["_history_list"], "paymentAmount")
        snapshot["usage_12m_count"] = len(month_rows)
        snapshot["paid_12m_count"] = len(snapshot["_history_list"])

        snapshot["_raw"] = {
            "account": account,
            "arrearage": arrearage,
            "payments": payments,
            "readings": readings,
        }
        snapshot["_matched"] = matched
        snapshot["cons_no"] = self.cons_no
        return snapshot


# ---------------------------------------------------------------------- helpers
def _pick(source: dict[str, Any], keys: list[str], fallback: Any = None) -> Any:
    for k in keys:
        value = source.get(k)
        if value not in (None, "", [], {}):
            return value
    return fallback


def _owe_records(arrearage: dict[str, Any]) -> list[dict[str, Any]]:
    """Return oweFeeRecordList sorted oldest->newest by ``ny`` (year-month)."""
    rows = arrearage.get("oweFeeRecordList")
    if not isinstance(rows, list):
        return []
    clean = [r for r in rows if isinstance(r, dict)]
    try:
        clean.sort(key=lambda r: str(r.get("ny") or ""))
    except Exception:  # noqa: BLE001
        pass
    return clean


def _month_readings(readings: Any) -> list[dict[str, Any]]:
    """Normalise ``/micro/readMeter/mrInfo`` rows, sorted oldest->newest by ``ym``.

    Keeps ``ym`` / ``thisNum`` (cumulative reading) / ``gasAmount`` (period usage m3)
    / ``lastNum`` / ``lastMrDate`` / ``thisYmd``.
    """
    rows = _as_records(readings) if not isinstance(readings, list) else readings
    if not isinstance(rows, list):
        return []
    out: list[dict[str, Any]] = []
    for r in rows:
        if isinstance(r, dict) and (r.get("ym") or r.get("thisNum") or r.get("gasAmount")):
            out.append(r)
    try:
        out.sort(key=lambda r: str(r.get("ym") or ""))
    except Exception:  # noqa: BLE001
        pass
    return out


def _as_records(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if isinstance(payload, dict):
        for key in ("result", "list", "records", "rows", "data", "items"):
            value = payload.get(key)
            if isinstance(value, list):
                return [x for x in value if isinstance(x, dict)]
        for value in payload.values():
            if isinstance(value, list) and value and isinstance(value[0], dict):
                return value
    return []


def to_number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        cleaned = value.replace(",", "").replace("元", "").strip()
        try:
            return float(cleaned)
        except ValueError:
            return None
    return None


def _sum_field(rows: list[dict[str, Any]], field: str) -> float | None:
    """Sum a numeric field across all rows; returns None if no valid data."""
    total = 0.0
    found = False
    for r in rows:
        val = to_number(r.get(field))
        if val is not None:
            total += val
            found = True
    return total if found else None
