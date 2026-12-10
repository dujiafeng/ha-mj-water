"""Constants for the 岷江水务 (Minjiang Water) integration."""

DOMAIN = "mj_water"
PLATFORMS = ["sensor"]

# Config keys
CONF_BASE_URL = "base_url"
CONF_MOBILE = "mobile"
CONF_PASSWORD = "password"
CONF_CONS_NO = "cons_no"
CONF_SCAN_INTERVAL = "scan_interval"

# Auth modes
CONF_AUTH_MODE = "auth_mode"
AUTH_MODE_PASSWORD = "password"
AUTH_MODE_TOKEN = "token"

# Imported (token fallback) credentials
CONF_TOKEN = "token"
CONF_SECRET = "secret"
CONF_PRIVATE_KEY = "private_key"
CONF_BUSY_TOKEN = "busy_token"
CONF_COOKIE = "cookie"

DEFAULT_BASE_URL = "https://m.cdmjwater.com"
DEFAULT_SCAN_INTERVAL = 180  # minutes

# Headers emulate the WeChat H5 微网厅 client
PART = "WECHAT"
DOMAIN_ID = "2"

# Integration storage keys
DATA_UPDATED = f"{DOMAIN}_data_updated"
