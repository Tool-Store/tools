# PLAN.md

## Tool goal

One place to shop groceries through AI across Swiggy Instamart and Zepto: compare prices, watch
items, and order safely, all through the shops' official MCP servers.

## Current state

- Phases 1-4 are built and checked on localhost for Instamart and Zepto: login, address, search,
  price comparison, watch list, cart, preview and order (orders only against a mocked shop).
- 19 MCP functions, 212 unit tests, `ruff check` clean.
- Left: `track_order`, and going live (phase 5).

## Files

See `ARCHITECTURE_INDEX.md` for every file and what it does.

New env vars (in `.env.example`): `CARTWISE_INSTAMART_MCP_URL`, `CARTWISE_ZEPTO_MCP_URL`,
`CARTWISE_PUBLIC_BASE_URL` (login callback base). No encryption key: Tool Store encrypts `data.secrets`.
Local testing points `TOOLSTORE_API_BASE` at the local backend (development), never the production API.

## Phases

### Phase 1 - Instamart connect and read (localhost)
- [x] `shop_auth.py`: discovery, dynamic client registration, PKCE login, refresh, logout
- [x] `shop_sessions.py` + `token_store.py`: encrypt before save, refresh before expiry, delete on disconnect
- [x] `connect_shop`, `connection_status`, `disconnect_shop`, `/oauth/callback` (41 unit tests, ruff clean)
- [x] Real login on localhost: Swiggy login page → `/oauth/callback` → encrypted save in dev user data
- [x] Instamart tools (17): `get_addresses`, `create_address`, `delete_address`, `search_products`,
      `add_gift_pack_to_cart`, `your_go_to_items`, `get_cart`, `update_cart`, `clear_cart`, `checkout`,
      `get_orders`, `track_order`, `get_delivery_status`, `report_error`, `get_payment_options`,
      `check_payment_status`, `confirm_order`
- Findings: search needs an `addressId` from `get_addresses` (prices and stock are per address);
  `update_cart` takes the full item list (`spinId`, `skuId`, `quantity`); `checkout` places the order
  directly; results carry MRP, offer price, unit price, stock and per-item max quantity.
- [x] `shops/instamart.py` adapter, `list_addresses`, `set_delivery_address`, `search_products`
      (68 unit tests, ruff clean; real read-only run on localhost: addresses listed, Home chosen,
      "amul butter" returned live prices and stock)
- Check: log in with a real number, search "amul butter", disconnect, confirm the token is gone

### Phase 2 - Instamart cart and safe ordering
- [x] `get_cart`, `add_to_cart`, `remove_from_cart` (86 unit tests, ruff clean). Real run on
      localhost: remove → add 1 butter → second add refused (Swiggy max 1) → remove → cart empty again.
      Findings: `update_cart` replaces the whole cart and needs at least one item (empty via
      `clear_cart`); cart `skuId` can differ from search `skuId`, so existing lines reuse cart ids.
- [x] `get_settings`, `update_settings` (max order value off by default, per Swiggy's checkout rules)
- [x] `order_guard.py` + `shop_orders.py`: `preview_order` with confirmation code; `place_order`
      checks the code, cart fingerprint, stock and limits; Cash on Delivery only (109 unit tests).
      Real run on localhost without ordering: preview issued a code, a wrong code was refused before
      checkout, a ₹100 limit blocked a ₹135 cart, cart restored to empty.
- [x] `list_orders`: passes Swiggy's order list through untouched (no recent orders existed to
      check the record shape against, so no fields are parsed). Real run: empty 15-day list.
- [ ] `track_order`: needs `orderId` + delivery lat/lng from a real order record; build once a
      recent Instamart order exists to inspect.
- [x] Swiggy review items: on 401 refresh the token once and retry; on 429 wait `Retry-After` (up to
      10 s) and retry once, else a clear "busy" message; 419 asks for a new login; checkout is never
      retried. Only the address id and label are stored, never the street line. (122 unit tests)
- [x] Real check: Home re-saved as id + label only; live Swiggy token refresh issued a new access
      token, rotated and saved the refresh token (30-day expiry); search still works after it.
- Check: unit tests for every refusal path (expired code, changed cart, over limit) and the order
  call itself against a mocked shop. No real orders are placed while testing.

### Publish to dev Tool Store
- [x] Shop logins moved to user data `secrets`; Cartwise has no encryption key of its own. Backend
      Dev API now encrypts `data.secrets` on every write (`core/utils/tool_secrets.py`,
      `apps/dev_api/tool_user_data/service.py`, 7 backend tests).
- [x] `tool-data.yaml` (14 functions then; 19 after phase 4, generated from the server), `Dockerfile`, `requirements.txt`,
      `README.md`, `prompts/usage.md`. Image built locally, started on port 8080, served 14 tools.
- [ ] Backend change deployed to dev before Cartwise is published (otherwise token refreshes from the
      hosted tool would be stored unencrypted).
- [x] Logged in to Swiggy again locally; tested from Claude Code against `localhost:8010`
      (connection status, search, add to cart, full bill). The item added through Cartwise showed up
      in the Swiggy app's cart on the phone, so it is the account's real cart.
- [ ] Publish from the dev console and test through Tool Store. `connect_shop` cannot work on the hosted
      tool until the login callback is public and Swiggy-approved (phase 5).

### Swiggy connection rules
- [x] Found while testing through Tool Store: every call opened a new Swiggy session, and two Cartwise
      copies shared one login, so Swiggy answered 429 even to the handshake. Swiggy's rate-limit page
      says "never create a new initialize handshake per tool invocation".
- [x] `shop_connections.py`: one session per user per shop, reused; replaced when the token changes
      or it drops; closed after 10 idle minutes. A watcher ends a waiting call when its session dies
      (the SDK can miss that). After a final 429, a 30 s cool-down answers "busy" without calling
      Swiggy. 135 unit tests, incl. a real in-process MCP server refusing calls with 401/429.
- [x] Real check after Swiggy's 429 cleared: Claude Code on localhost added items to Instamart and Zepto
      in bulk on reused sessions, kept existing cart items, and showed both bills (no orders placed).
- Finding: the Swiggy app and Cartwise share the account's cart per delivery address; with the app
  on another address it shows (and may replace) a different cart.

### Phase 3 - Zepto
- [x] Login: same OAuth code; Zepto accepted `http://localhost:8010/oauth/callback` at registration
      (a different callback is refused with `uri_not_registered_for_client`). Logged in locally.
- [x] Zepto tools (23) listed. Findings: the address and store are chosen per session
      (`select_saved_address`); prices are in paise; `update_cart` upserts (quantity 0 removes) and needs
      a `deviceId`; the cart survives new sessions but is separate from the Zepto app's cart;
      `view_cart` has no fees, the full bill comes from `create_order` with `confirmOrder: false`.
- [x] `shops/zepto.py` + shared adapter functions (`session_setup`, `cart_update`, `preview_call`);
      Instamart unchanged in behaviour. 160 unit tests.
- [x] Real run through Cartwise on one reused session: Sughad address, search (Amul butter ₹66),
      cart, preview ₹105 (₹30 delivery, ₹9 packaging; no order placed), remove and add back.

### Fewer shop requests
- [x] Bulk search (up to 15 products) and bulk add (up to 15 items, one cart update). Zepto's address is
      selected once per session, not before every call; Swiggy's update reply is used as the cart.
      Real Zepto run: 3 products searched in 1 request after the handshake; 2 items added in 3 requests.
      174 unit tests.

### Phase 4 - Compare and watch list
- [x] `price_compare.py`: pack sizes (g/kg/ml/l/pcs, multipacks before or after the size, weight
      preferred over piece count), name similarity, unit price, cheaper shop ("same price" when equal);
      unsure matches marked for the user to check. Shops that aren't ready are skipped with the reason.
- [x] `watch_store.py` + `watch_list.py`: add/remove/list, `check_watch_list` with the 25-item and
      15-minute limits, bulk searches in chunks of 15. 207 unit tests.
- [x] Real run on both shops: butter 100 g, Dairy Milk 20.2 g and tomato 500 g matched as the same
      product (all equal price that day). First run exposed and fixed a "20.2 g x 9" multipack and a
      "1 pc (35 g)" size. Watch list add, check (waits 15 min) and remove worked on Zepto.

### Phase 5 - Go live (separate task)
- [ ] Backend: support Swiggy/Zepto as OAuth providers in tool activation
      (`backend/apps/ui_api/tools/activate/service.py` handles Google only today)
- [ ] Check the webapp activation screen shows the new providers correctly
- [ ] Apply to Swiggy Builders Club with the HTTPS callback; ask Zepto to allowlist it
- [ ] Ask Zepto about commercial use before a paid launch
- [ ] `tool-data.yaml` activation steps, Dockerfile, README, ARCHITECTURE_INDEX.md

## Definition of done (per phase)

- Every MCP function validates inputs before calling a shop
- Tests cover success, failure and edge cases with mocked shop servers
- `ruff` and `pytest` pass
- Real localhost check done as listed in the phase
- No tokens, phone numbers or addresses in logs

## Verification commands

```bash
python -m py_compile *.py
ruff check .
pytest tests/
python -c "import server; server.create_server()"
```

## Risks

- Shop MCP tool names or responses may change; adapters keep that change in one file.
- Swiggy docs disagree on whether third-party apps are allowed yet; production depends on approval.
- The same product can be named differently on each shop; compare shows unsure matches as such.
- Every order is real, so `place_order` with a valid code is only tested against the mocked shop.
- Pending logins and order codes live in process memory; running more than one container replica
  needs a shared store for them (go-live task). The token refresh lock is per process too.
- Every save replaces the user's whole Tool Store data document, so two saves landing at the same
  moment (e.g. a token refresh and a watch-list save) can overwrite each other. Fixing it needs a
  partial-update endpoint in the Tool Store Dev API.
