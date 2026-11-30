# PROJECT.md (Tool Definition)

Cartwise is an MCP tool for Indian quick-commerce grocery shopping. It connects to the official
Swiggy Instamart and Zepto MCP servers on the user's behalf. It adds the features those servers
don't have on their own: price comparison across both shops, a watch list with back-in-stock
checks, and safety limits on ordering.

Cartwise runs as an MCP server for the user's AI client and as an MCP client to the shops'
official servers. It never scrapes websites or calls private app endpoints.

## It should

- Let a user connect their own Swiggy Instamart and/or Zepto account with phone + OTP on the
  shop's own login page (OAuth 2.1 + PKCE). Cartwise never sees the OTP.
- Search products on one or both shops.
- Compare the same product across both shops by price, unit price (₹ per 100 g / 100 ml / piece)
  and stock.
- Keep a per-user watch list and report price drops and back-in-stock items when asked.
- View and change the cart on either shop.
- Place an order only after a bill preview the user has confirmed, within the user's limits.
- Show order history and order status.

## It should not

- Take payments. v1 is Cash on Delivery only.
- Scrape any website or use any unofficial API (Blinkit is out of scope; it has no official API).
- Run background jobs or send push notifications in v1. Watch-list checks run when the user or
  the AI asks.
- Store OTPs, passwords or session cookies.

## MCP functions (v1)

Account
- `connect_shop` - Start login for `instamart` or `zepto`; returns the login URL.
- `connection_status` - Which shops are connected and when tokens expire.
- `disconnect_shop` - Log out on the shop's side and delete stored tokens.

Delivery address
- `list_addresses` - The user's saved addresses on a shop.
- `set_delivery_address` - Pick the address used for prices, stock and orders on that shop until
  changed; every result shows "delivering_to".

Shopping
- `search_products` - Search up to 15 products in one go; returns name, size, price, MRP, stock per query.
  Zepto searches them in one request; Swiggy needs one request per product.
- `compare_prices` - Search every connected shop and line up the same product (name + pack size) with
  price, unit price and the cheaper shop; unsure matches are marked for the user to check. Item prices
  only: fees differ by shop, so `preview_order` on each shop compares full bills.

Watch list
- `add_to_watch_list` / `remove_from_watch_list` / `list_watch_list` - Up to 25 items; each remembers
  the search text that found it, which is how it is checked again.
- `check_watch_list` - Re-check items not checked in the last 15 minutes (bulk search per shop) and
  report back in stock, price drops, out of stock and no longer listed.

Cart and orders
- `get_cart` - Items, full bill with every fee, and the amount to pay.
- `add_to_cart` - Add up to 15 items in one cart update; items already in the cart are kept.
- `remove_from_cart` - Remove one item; every other item stays.
- `preview_order` - Bill (items, fees, total, address, COD) plus a short-lived confirmation code.
- `place_order` - Place the order with the confirmation code; refused if the cart changed or a
  limit is exceeded.
- `list_orders` - Recent orders as the shop returns them (Instamart keeps 15 days).
- `track_order` - Live status of one order (pending: needs a real order record to build against).

Settings
- `get_settings` / `update_settings` - The user's own maximum order value (0 = off, the default).

## Safety limits

- Every order needs `preview_order` followed by `place_order` with its confirmation code.
- The code is single-use, expires after 5 minutes, belongs to one user, and is tied to the exact
  items, prices, total and address that were previewed. Any change means a new preview.
- Out-of-stock items block the preview. A failed checkout is never retried automatically.
- Max 10 of any one item, plus the shop's own per-item limit.
- Max order value: off by default (Swiggy's checkout rules ask tools not to cap cart value); the
  user can turn on their own limit with `update_settings`.
- Watch list: max 25 items, and each item is checked at most once every 15 minutes.

## Technical stack

- Python 3.11, MCP Python SDK (server and client, including its OAuth client support)
- Official MCP servers: `https://mcp.swiggy.com/im`, `https://mcp.zepto.co.in/mcp`
- Zepto keeps its cart under a device key Cartwise sends (a hash of the Tool Store user id); that cart
  is separate from the Zepto app's cart. Swiggy's cart is the same one the Swiggy app shows.
- Tool Store Developer API for per-user data; shop logins live under `data.secrets`, which Tool Store
  encrypts at rest and decrypts only for this tool

## Constraints

- Swiggy terms (section 15) allow third-party AI assistants; production access needs Swiggy
  Builders Club approval.
- Zepto terms (10.4) allow access only through Zepto-provided interfaces, so only the official MCP
  is used. Commercial use (10.2) needs confirmation from Zepto before a paid launch.
- Tool Store activation OAuth currently supports Google only, so going live needs a backend change
  (see PLAN.md, phase 5).
- Never log tokens, phone numbers or addresses.
- Store only what is needed: encrypted tokens, the chosen address id and label (no street line),
  and the user's optional order limit.
- Handle shop errors the way Swiggy asks: refresh on 401, honour `Retry-After` on 429, never
  retry checkout automatically.
- One long-lived MCP session per user per shop, never a new handshake per call (Swiggy's
  connection rule). After a final 429, Cartwise stays away from the shop for at least 30 seconds.
