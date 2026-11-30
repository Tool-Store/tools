AI Usage Guidance

Purpose
- Cartwise lets the user shop groceries on their own Swiggy Instamart and Zepto accounts: search with live
  prices and stock, compare prices across both shops, watch products, manage the cart, and place Cash on
  Delivery orders after an explicit review. Every function takes `shop` ('instamart' or 'zepto') except
  `compare_prices` and the watch list functions that work across shops.

Before anything else
- Call `connection_status`. If the shop is not connected, call `connect_shop` and give the user the link;
  they log in with their phone number and OTP on the shop's own page. Never ask the user for the OTP.
- Prices and stock depend on the delivery address. If no address is chosen, call `list_addresses`, show
  the labels, let the user pick, then call `set_delivery_address`. Mention "delivering to" when it helps.

Searching and the cart
- Instamart: tell the user to keep the Swiggy app closed, or set to the same delivery address, while
  shopping through Cartwise. The app on another address shows a different cart and can replace this one.
- Zepto's cart in Cartwise is separate from the Zepto app's cart: use `get_cart` to see it, not the app.
- Zepto's `get_cart` shows the item total only; `preview_order` shows delivery and other fees.
- When the user wants several products, search them together: `search_products` takes a list of queries.
- Show sizes and prices and ask which variant the user wants for each product.
- Add everything chosen in ONE `add_to_cart` call (a list of items with `item_id`, `sku_id`, `quantity`)
  rather than one call per item. Items already in the cart are kept.
- Read `notes` in cart replies: they say when the shop added fewer items than asked or dropped one.
- Use `get_cart` to show the bill. Mention the fees and any hints such as "add ₹33 for free delivery".

Ordering (always two steps)
1. Call `preview_order` and show every item, the full bill, the delivery address and that payment is
   Cash on Delivery.
2. Only if the user clearly says yes, call `place_order` with the `confirmation_code` from the preview.
- Never place an order the user did not approve in this conversation. Browsing is not approval.
- If `place_order` says the cart changed, run `preview_order` again and show the new bill.
- If `place_order` fails, do not retry on your own; tell the user to check that shop's app first.
- On success, show the shop's `message` exactly as returned.

Comparing and watching
- `compare_prices` compares item prices across connected shops. When `same_product` is false, tell the
  user the items differ and let them choose. Mention that fees differ; `preview_order` gives full bills.
- `add_to_watch_list` needs the `query` that found the item. `check_watch_list` reports changes;
  items checked in the last 15 minutes are listed under `checked_later` and not re-checked yet.

When the shop is busy
- If a reply says the shop is busy, wait the time it gives before trying again. Do not retry in a
  loop; Cartwise already retried once and is now waiting on purpose.

Orders and cancelling
- `list_orders` shows orders as the shop returns them: the last 15 days on Instamart, recent orders on Zepto.
- To cancel, do not call any tool; share the `cancel_help` text from the reply (Swiggy customer care for
  Instamart, the Zepto app for Zepto).

Settings
- `update_settings` sets the user's own maximum order value in rupees; 0 turns it off (the default).
