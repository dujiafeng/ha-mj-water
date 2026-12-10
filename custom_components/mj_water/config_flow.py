"""Config flow for the Minjiang Water integration."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import MjWaterApiClient, MjWaterError
from .const import (
    AUTH_MODE_PASSWORD,
    AUTH_MODE_TOKEN,
    CONF_AUTH_MODE,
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

_LOGGER = logging.getLogger(__name__)

_SCAN = vol.All(vol.Coerce(int), vol.Range(min=5, max=43200))


class MjWaterConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for 岷江水务."""

    VERSION = 1

    def __init__(self) -> None:
        self._pending: dict[str, Any] = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return MjWaterOptionsFlow(config_entry)

    # ------------------------------------------------------------------ menu
    async def async_step_user(self, user_input=None):
        """Let the user pick an authentication mode."""
        return self.async_show_menu(
            step_id="user",
            menu_options=[AUTH_MODE_PASSWORD, AUTH_MODE_TOKEN],
        )

    # -------------------------------------------------------------- password
    async def async_step_password(self, user_input=None):
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input[CONF_AUTH_MODE] = AUTH_MODE_PASSWORD
            ok, errors = await self._validate(user_input)
            if ok:
                return await self._create_entry(user_input, f"岷江水务 {user_input[CONF_CONS_NO]}")
        return self.async_show_form(
            step_id="password",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_MOBILE, default=(user_input or {}).get(CONF_MOBILE, "")): str,
                    vol.Required(CONF_PASSWORD, default=(user_input or {}).get(CONF_PASSWORD, "")): str,
                    vol.Required(CONF_CONS_NO, default=(user_input or {}).get(CONF_CONS_NO, "")): str,
                    vol.Optional(CONF_BASE_URL, default=(user_input or {}).get(CONF_BASE_URL, DEFAULT_BASE_URL)): str,
                    vol.Optional(CONF_SCAN_INTERVAL, default=(user_input or {}).get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)): _SCAN,
                }
            ),
            errors=errors,
        )

    # ----------------------------------------------------------------- token
    async def async_step_token(self, user_input=None):
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input[CONF_AUTH_MODE] = AUTH_MODE_TOKEN
            ok, errors = await self._validate(user_input)
            if ok:
                return await self._create_entry(user_input, f"岷江水务 {user_input[CONF_CONS_NO]} (token)")
        ui = user_input or {}
        return self.async_show_form(
            step_id="token",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_TOKEN, default=ui.get(CONF_TOKEN, "")): str,
                    vol.Required(CONF_CONS_NO, default=ui.get(CONF_CONS_NO, "")): str,
                    vol.Optional(CONF_BUSY_TOKEN, default=ui.get(CONF_BUSY_TOKEN, "")): str,
                    vol.Optional(CONF_COOKIE, default=ui.get(CONF_COOKIE, "")): str,
                    vol.Optional(CONF_BASE_URL, default=ui.get(CONF_BASE_URL, DEFAULT_BASE_URL)): str,
                    vol.Optional(CONF_SCAN_INTERVAL, default=ui.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)): _SCAN,
                }
            ),
            errors=errors,
        )

    # ------------------------------------------------------------- validation
    async def _validate(self, user_input: dict[str, Any]) -> tuple[bool, dict[str, str]]:
        session = async_get_clientsession(self.hass)
        client = MjWaterApiClient(
            session=session,
            base_url=user_input.get(CONF_BASE_URL, DEFAULT_BASE_URL),
            cons_no=user_input[CONF_CONS_NO],
            auth_mode=user_input[CONF_AUTH_MODE],
            mobile=user_input.get(CONF_MOBILE, ""),
            password=user_input.get(CONF_PASSWORD, ""),
            token=user_input.get(CONF_TOKEN) or None,
            secret=user_input.get(CONF_SECRET) or None,
            private_key=user_input.get(CONF_PRIVATE_KEY) or None,
            busy_token=user_input.get(CONF_BUSY_TOKEN) or None,
            cookie=user_input.get(CONF_COOKIE) or None,
        )
        try:
            await client.login()
            await client.get_account_info()
        except MjWaterError as err:
            _LOGGER.error("mj_water 配置校验失败: %s", err)
            msg = str(err)
            if "登录" in msg or "token" in msg.lower() or "私钥" in msg:
                return False, {"base": "invalid_auth"}
            return False, {"base": "cannot_connect"}
        return True, {}

    async def _create_entry(self, user_input: dict[str, Any], title: str):
        await self.async_set_unique_id(f"mj_{user_input[CONF_CONS_NO]}")
        self._abort_if_unique_id_configured()
        # Drop empty optional fields so the entry stays clean.
        data = {k: v for k, v in user_input.items() if v not in ("", None)}
        return self.async_create_entry(title=title, data=data)


class MjWaterOptionsFlow(config_entries.OptionsFlow):
    """Allow adjusting scan interval without re-entering credentials."""

    def __init__(self, config_entry) -> None:
        self.config_entry = config_entry

    async def async_step_init(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)
        current = self.config_entry.options.get(
            CONF_SCAN_INTERVAL,
            self.config_entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
        )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {vol.Optional(CONF_SCAN_INTERVAL, default=current): _SCAN}
            ),
        )
