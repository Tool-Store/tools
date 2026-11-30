"""Fixed values for Cartwise: supported shops, env settings, timeouts and user-facing messages."""

import os
from enum import Enum


class Shop(str, Enum):
    INSTAMART = "instamart"
    ZEPTO = "zepto"


PUBLIC_BASE_URL_ENV = "CARTWISE_PUBLIC_BASE_URL"
OAUTH_CALLBACK_PATH = "/oauth/callback"

CLIENT_NAME = "Cartwise"
HTTP_TIMEOUT_SECONDS = 20.0
# Shop tools stream their answer, and search can take longer than a plain HTTP call.
SHOP_READ_TIMEOUT_SECONDS = 60.0
# On HTTP 429 wait as the shop asks, but never hold a chat reply longer than this.
MAX_RETRY_AFTER_SECONDS = 10.0
DEFAULT_RETRY_AFTER_SECONDS = 2.0
# After the shop says "too many requests", stay away at least this long instead of retrying into the cap.
SHOP_BUSY_BACKOFF_SECONDS = 30.0
# Swiggy asks for one long-lived session per user; idle ones are closed after this.
SHOP_CONNECTION_IDLE_SECONDS = 600
# How long to wait for a dropped connection to report why it dropped.
CONNECTION_CLOSE_WAIT_SECONDS = 2.0
PENDING_LOGIN_TTL_SECONDS = 600
# Refresh a little early so a token never expires mid-call.
TOKEN_REFRESH_MARGIN_SECONDS = 120

# Tool Store encrypts everything under this key at rest.
USER_DATA_SECRETS_KEY = "secrets"
USER_DATA_ADDRESSES_KEY = "delivery_addresses"
USER_DATA_MAX_ORDER_VALUE_KEY = "max_order_value"
ORDER_CODE_TTL_SECONDS = 300
CASH_ON_DELIVERY = "Cash on Delivery"
MAX_ADDRESS_PAGES = 5
MAX_QUERY_LENGTH = 256
MAX_SIMILAR_PRODUCTS = 10
# Cartwise's own cap per item, on top of any limit the shop sets.
MAX_ITEM_QUANTITY = 10
# Most products one bulk search or one bulk add takes at once.
MAX_BULK_ITEMS = 15
# Price comparison looks at each shop's top results and needs this much name overlap to call two items the same.
COMPARE_TOP_PRODUCTS = 10
COMPARE_MIN_NAME_SIMILARITY = 0.5
# Watch list size and how often one item may be re-checked, to keep shop traffic low.
MAX_WATCH_ITEMS = 25
WATCH_CHECK_INTERVAL_SECONDS = 900
USER_DATA_WATCH_LIST_KEY = "watch_list"

LOGIN_SUCCESS_PAGE = (
    "<html><body style='font-family:sans-serif;text-align:center;padding-top:15vh'>"
    "<h2>{shop} is connected to Cartwise</h2><p>You can close this tab and go back to your AI chat.</p>"
    "</body></html>"
)
LOGIN_FAILED_PAGE = (
    "<html><body style='font-family:sans-serif;text-align:center;padding-top:15vh'>"
    "<h2>Login did not finish</h2><p>{reason}</p><p>Ask your AI to run connect_shop again.</p>"
    "</body></html>"
)


def parse_shop(value: str) -> Shop:
    """Turn user input like 'Instamart' into a Shop, or explain the valid choices."""
    try:
        return Shop(value.strip().lower())
    except ValueError:
        choices = ", ".join(shop.value for shop in Shop)
        raise ValueError(f"Unknown shop '{value}'. Choose one of: {choices}.") from None


def require_env(name: str) -> str:
    """Read a required env var or fail with the name of what is missing."""
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing environment variable {name}. Set it in Cartwise/.env (see .env.example).")
    return value


def oauth_redirect_uri() -> str:
    return require_env(PUBLIC_BASE_URL_ENV).rstrip("/") + OAUTH_CALLBACK_PATH
