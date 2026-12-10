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
        except MjWaterError as err:
            raise UpdateFailed(f"岷江水务接口错误: {err}") from err
        except Exception as err:  # noqa: BLE001
            raise UpdateFailed(f"更新失败: {err}") from err

        ar = arrearage if isinstance(arrearage, dict) else {}
        acc = account if isinstance(account, dict) else {}
        records = _owe_records(ar)
        latest = records[-1] if records else {}  # list is oldest->newest by ``ny``

        snapshot: dict[str, Any] = {}
        matched: dict[str, str | None] = {}

        # --- balance / arrears ---
        snapshot["balance"] = _pick(ar, ["balance"], fallback=acc.get("presBalance"))
        matched["balance"] = "balance" if ar.get("balance") is not None else "presBalance"
        snapshot["pres_balance"] = acc.get("presBalance")
        snapshot["owe"] = _pick(ar, ["qfje", "allFee"])
        matched["owe"] = "qfje" if ar.get("qfje") is not None else "allFee"
        snapshot["sewage_fee"] = ar.get("zwsclf")

        # --- current period usage & fee (latest bill period) ---
        snapshot["period_usage"] = _pick(latest, ["byyl"])
        snapshot["period_fee"] = _pick(latest, ["byys", "bysf"])
        snapshot["period_month"] = latest.get("ny")
        matched["period_usage"] = "byyl" if latest.get("byyl") is not None else None
        matched["period_fee"] = "byys" if latest.get("byys") is not None else None

        # --- meter reading ---
        snapshot["last_reading"] = _pick(ar, ["lastNum", "thisRdNum"])
        matched["last_reading"] = (
            "lastNum" if ar.get("lastNum") is not None else "thisRdNum"
        )

        # --- identity ---
        snapshot["user_name"] = acc.get("userName") or ar.get("yhmc")
        snapshot["address"] = acc.get("gasAddress") or ar.get("yhdz")
        matched["user_name"] = "userName" if acc.get("userName") else None
        matched["address"] = "gasAddress" if acc.get("gasAddress") else None

        # --- payment history ---
        history = _as_records(payments)
        snapshot["_history_list"] = history
        snapshot["_owe_records"] = records

        snapshot["_raw"] = {
            "account": account,
            "arrearage": arrearage,
            "payments": payments,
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
