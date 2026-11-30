# ARCHITECTURE_INDEX.md (Tool Architecture Map)

## Tool tree

```text
.
├─ server.py             # MCP functions grouped by area (connection, catalog, cart, order, settings) + /oauth/callback
├─ constants.py          # Shop enum, env names, limits, timeouts, login page text
├─ toolstore_client.py   # Current user identity (JWT checked against user-id header) + Tool Store user data
├─ token_store.py        # Shop logins in user data `secrets` (encrypted at rest by Tool Store)
├─ settings_store.py     # User choices in user data (delivery address per shop, optional max order value)
├─ shop_auth.py          # OAuth 2.1 + PKCE with a shop: discovery, registration, code exchange, refresh, logout
├─ shop_sessions.py      # Connection lifecycle: connect, finish login, fresh access token, disconnect, status
├─ shop_client.py        # Calls a shop tool; retry rules (401 refresh, 429 wait, dropped connection), busy cool-down
├─ shop_connections.py   # One long-lived MCP session per user per shop, reused for every call; closed when idle
├─ shop_catalog.py       # Addresses and product search in shop-neutral shapes
├─ shop_cart.py          # Cart view/add/remove; always merges with the current cart, enforces quantity limits
├─ shop_orders.py        # preview_order, place_order (code, stock and limit checks, checkout), list_orders
├─ order_guard.py        # Single-use 5-minute codes tied to user, cart, total and address
├─ price_compare.py      # Cross-shop comparison: pack-size parsing, name matching, unit prices, cheaper shop
├─ watch_list.py         # Watch list rules: add/remove/list, due checks (15 min), back-in-stock and price drops
├─ watch_store.py        # Watch list saved in Tool Store user data
├─ catalog.py            # Shop-neutral dataclasses: Address, Product, Variant, SearchResult, Cart, CartItem, CartLine, BillLine
├─ shops/
│  ├─ __init__.py        # Adapter lookup per shop + shop MCP URL from env
│  ├─ instamart.py       # Swiggy Instamart: tool names, request args, search/cart parsing, logout path
│  └─ zepto.py           # Zepto: address selection per session, paise prices, upsert cart, preview via create_order
├─ tests/                # One test_<file>.py per code file; fake Tool Store and fake shop in conftest.py
├─ prompts/usage.md      # Guidance for AIs: address first, preview before ordering, cancel via Swiggy care
├─ tool-data.yaml        # Tool Store contract, generated from the server's own tool schemas
├─ Dockerfile            # Runtime image; both shop URLs as ENV defaults; never copies .env
├─ requirements.txt      # Pinned direct dependencies
├─ .env.example          # Local settings (local backend, shop URLs, callback base URL)
└─ README.md / PROJECT.md / PLAN.md / ARCHITECTURE_INDEX.md
```

## Request flow

1. AI client → `server.py` function → `current_identity()` (Tool Store headers, or `.env` locally).
2. `shop_catalog.py` reads the chosen address (`settings_store.py`) and picks the shop adapter (`shops/`).
3. `shop_client.py` gets a fresh token from `shop_sessions.py` (refreshing and re-saving it via
   `token_store.py` when close to expiry), takes the user's open session from `shop_connections.py`
   (opening one only if needed) and calls the shop's official MCP server over it.
4. The adapter parses the shop's answer into `catalog.py` shapes, which go back to the AI.

Login: `connect_shop` → `shop_auth.start_login` returns the shop's login URL → the user logs in with
phone + OTP on the shop's page → the shop redirects to `/oauth/callback` → `shop_sessions.finish_login`
exchanges the code and saves encrypted tokens.

## Ownership boundaries

- Only `shops/<shop>.py` knows a shop's tool names and response fields. Every adapter offers the same
  functions: `session_setup`, `search_calls`/`parse_searches`, `cart_update`, `parse_cart`/`parse_cart_reply`,
  `preview_call`/`parse_preview`, `checkout_args`, `orders_args`, plus address helpers and constants.
- Session setup (e.g. Zepto's address) runs once per open session and again only when it changes.
- Only `shop_auth.py` speaks OAuth; it never stores anything.
- Only `token_store.py`, `settings_store.py` and `watch_store.py` write user data, through `toolstore_client.py`.
- `server.py` holds no business logic.

## Where changes belong

- New shop → `shops/<shop>.py` + register it in `shops/__init__.py` + add to `Shop` in `constants.py`.
- New MCP function → `server.py` (registration) + the owning service file.
- New user preference → `settings_store.py`.
- Matching or unit-price rules → `price_compare.py` (pure functions, no I/O).

## Dependencies

- External: shop MCP servers (`mcp.swiggy.com/im`, `mcp.zepto.co.in/mcp`), Tool Store Developer API.
- Runtime: `mcp`, `httpx`, `python-dotenv`, `starlette` (via `mcp`); pinned in `requirements.txt`.

## Update rule

If files or modules move, update this file in the same change.
