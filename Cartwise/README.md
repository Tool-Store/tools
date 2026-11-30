Cartwise MCP Tool

Overview
- Grocery shopping through an AI on the user's own Swiggy Instamart and Zepto accounts, using the shops'
  official MCP servers (`https://mcp.swiggy.com/im`, `https://mcp.zepto.co.in/mcp`). No scraping and no
  private app endpoints.
- Search with live prices and stock, compare the same product across both shops, watch products for
  price drops and coming back in stock, manage a cart that never drops existing items, see the full bill
  with fees, and place Cash on Delivery orders that need a preview plus a single-use confirmation code.

Functions (19)
- Connection: `connect_shop`, `connection_status`, `disconnect_shop`
- Address: `list_addresses`, `set_delivery_address`
- Shopping: `search_products`, `compare_prices`
- Watch list: `add_to_watch_list`, `remove_from_watch_list`, `list_watch_list`, `check_watch_list`
- Cart: `get_cart`, `add_to_cart`, `remove_from_cart`
- Orders: `preview_order`, `place_order`, `list_orders`
- Settings: `get_settings`, `update_settings`

How login works
- `connect_shop` returns the shop's own login page; the user enters their phone number and OTP there.
  The shop redirects to `<CARTWISE_PUBLIC_BASE_URL>/oauth/callback`, where Cartwise saves the login in the
  user's Tool Store data under `secrets` (encrypted at rest by Tool Store).
- Both shops accept `http://localhost` callbacks for development. A hosted callback needs an HTTPS URL
  approved by Swiggy and allowed by Zepto, so new logins work locally until that is in place.

Files
- `ARCHITECTURE_INDEX.md`: what each file does and how a request flows through them. Start here.
- `PROJECT.md`: what Cartwise does and does not do, and its safety limits.
- `PLAN.md`: what is built, how it was checked, and what is left.
- `tool-data.yaml`: Tool Store contract (generated from the server's own tool schemas).
- `Dockerfile` / `requirements.txt`: container runtime with pinned dependencies; no `.env` is copied.
- `.env.example`: settings for local runs.
- `prompts/usage.md`: guidance for AIs using the tool.

Run locally
```bash
cp .env.example .env   # fill in TOOLSTORE_JWT and TOOLSTORE_DEV_SLUG for your local backend
python server.py       # MCP at http://localhost:8010/mcp
pytest tests/
```
