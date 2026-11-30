"""Cartwise MCP server: registers the MCP functions and the shop login callback route."""

import html
import logging
import os
from dataclasses import asdict
from typing import Annotated, Any

import httpx
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, Field
from starlette.datastructures import QueryParams
from starlette.requests import Request
from starlette.responses import HTMLResponse

from catalog import CartLine
from constants import LOGIN_FAILED_PAGE, LOGIN_SUCCESS_PAGE, MAX_BULK_ITEMS, OAUTH_CALLBACK_PATH, parse_shop
from order_guard import OrderGuard
from price_compare import PriceComparer
from settings_store import SettingsStore
from shop_auth import ShopAuth
from shop_cart import ShopCart
from shop_catalog import ShopCatalog
from shop_client import ShopClient
from shop_connections import ShopConnections
from shop_orders import ShopOrders
from shop_sessions import ShopSessions
from toolstore_client import ToolStoreClient, current_identity
from watch_list import WatchList

logger = logging.getLogger(__name__)

ShopArg = Annotated[str, Field(description="Which shop to use: 'instamart' (Swiggy Instamart) or 'zepto'.")]
ItemIdArg = Annotated[str, Field(description="The variant's item_id from search_products or get_cart.")]


class CartItemInput(BaseModel):
    item_id: str = Field(description="The variant's item_id from search_products.")
    sku_id: str | None = Field(default=None, description="The variant's sku_id from search_products (Zepto needs it).")
    quantity: int = Field(default=1, description="How many to add (1-10).")


def _setup_logging() -> None:
    level = os.getenv("LOG_LEVEL", "INFO").upper()
    logging.basicConfig(level=getattr(logging, level, logging.INFO))


def _failed_page(reason: str) -> HTMLResponse:
    return HTMLResponse(LOGIN_FAILED_PAGE.format(reason=html.escape(reason)), status_code=400)


async def handle_oauth_callback(sessions: ShopSessions, params: QueryParams) -> HTMLResponse:
    """Finish a shop login when the shop redirects the user's browser back to Cartwise."""
    if params.get("error"):
        return _failed_page(f"The shop said: {params.get('error_description') or params['error']}.")
    code, state = params.get("code"), params.get("state")
    if not code or not state:
        return _failed_page("The shop did not send back a login code.")
    try:
        shop = await sessions.finish_login(state, code)
    except (ValueError, RuntimeError) as err:
        logger.warning("Shop login callback failed: %s", err)
        return _failed_page(str(err))
    return HTMLResponse(LOGIN_SUCCESS_PAGE.format(shop=html.escape(shop.value.title())))


def _register_connection_tools(server: FastMCP, sessions: ShopSessions) -> None:
    @server.tool()
    async def connect_shop(shop: ShopArg = "instamart") -> dict[str, Any]:
        """Start logging in to a shop ('instamart' or 'zepto'). Returns a link the user opens to log in with phone + OTP."""
        return await sessions.connect(parse_shop(shop), current_identity())

    @server.tool()
    async def connection_status() -> dict[str, Any]:
        """Show which shops are connected and when each login expires."""
        return await sessions.status(current_identity())

    @server.tool()
    async def disconnect_shop(shop: ShopArg = "instamart") -> dict[str, Any]:
        """Log out of a shop and delete the saved login from Cartwise."""
        return await sessions.disconnect(parse_shop(shop), current_identity())

    @server.custom_route(OAUTH_CALLBACK_PATH, methods=["GET"])
    async def oauth_callback(request: Request) -> HTMLResponse:
        return await handle_oauth_callback(sessions, request.query_params)


def _register_catalog_tools(server: FastMCP, catalog: ShopCatalog) -> None:
    @server.tool()
    async def list_addresses(shop: ShopArg = "instamart") -> dict[str, Any]:
        """List the user's saved delivery addresses on a shop so they can pick one."""
        chosen_shop = parse_shop(shop)
        addresses = await catalog.list_addresses(chosen_shop, current_identity())
        return {"shop": chosen_shop.value, "addresses": [asdict(address) for address in addresses]}

    @server.tool()
    async def set_delivery_address(
        address_id: Annotated[str, Field(description="An id from list_addresses.")], shop: ShopArg = "instamart"
    ) -> dict[str, Any]:
        """Use this saved address for prices, stock and orders on the shop until the user picks another."""
        chosen_shop = parse_shop(shop)
        address = await catalog.set_delivery_address(chosen_shop, current_identity(), address_id)
        return {"shop": chosen_shop.value, "delivering_to": asdict(address)}

    @server.tool()
    async def search_products(
        queries: Annotated[
            list[str], Field(description=f"One or more products to look for (up to {MAX_BULK_ITEMS}), e.g. ['amul butter', 'bread'].")
        ],
        shop: ShopArg = "instamart",
    ) -> dict[str, Any]:
        """Search a shop for one or many products in one go at the chosen address; returns sizes, MRP, offer price and stock."""
        return await catalog.search(parse_shop(shop), current_identity(), queries)


def _register_cart_tools(server: FastMCP, cart: ShopCart) -> None:
    @server.tool()
    async def get_cart(shop: ShopArg = "instamart") -> dict[str, Any]:
        """Show the cart on a shop: items, full bill with fees, and the amount to pay."""
        return await cart.view(parse_shop(shop), current_identity())

    @server.tool()
    async def add_to_cart(
        items: Annotated[list[CartItemInput], Field(description=f"Items to add in one go (up to {MAX_BULK_ITEMS}).")],
        shop: ShopArg = "instamart",
    ) -> dict[str, Any]:
        """Add one or many product variants to the cart in a single update; items already in the cart are kept."""
        additions = [CartLine(item.item_id, item.sku_id, item.quantity) for item in items]
        return await cart.add(parse_shop(shop), current_identity(), additions)

    @server.tool()
    async def remove_from_cart(item_id: ItemIdArg, shop: ShopArg = "instamart") -> dict[str, Any]:
        """Remove one item from the cart; every other item stays."""
        return await cart.remove(parse_shop(shop), current_identity(), item_id)


def _register_order_tools(server: FastMCP, orders: ShopOrders) -> None:
    @server.tool()
    async def preview_order(shop: ShopArg = "instamart") -> dict[str, Any]:
        """Show the final bill, address and payment (Cash on Delivery) and get a 5-minute confirmation code. Places nothing."""
        return await orders.preview(parse_shop(shop), current_identity())

    @server.tool()
    async def place_order(
        confirmation_code: Annotated[str, Field(description="The code preview_order returned, used only after the user said yes.")],
        shop: ShopArg = "instamart",
    ) -> dict[str, Any]:
        """Place the order the user just approved, using the code from preview_order. Refused if the cart changed since."""
        return await orders.place(parse_shop(shop), current_identity(), confirmation_code)

    @server.tool()
    async def list_orders(
        active_only: Annotated[bool, Field(description="Only orders still on the way.")] = False,
        cursor: Annotated[str | None, Field(description="Cursor from the previous page for older orders.")] = None,
        shop: ShopArg = "instamart",
    ) -> dict[str, Any]:
        """Recent orders on a shop (Instamart keeps 15 days); active_only for orders still on the way; cursor for older pages."""
        return await orders.history(parse_shop(shop), current_identity(), active_only, cursor)


def _register_compare_tools(server: FastMCP, comparer: PriceComparer) -> None:
    @server.tool()
    async def compare_prices(
        queries: Annotated[list[str], Field(description=f"Products to compare across shops (up to {MAX_BULK_ITEMS}).")],
    ) -> dict[str, Any]:
        """Compare products across every connected shop: same item by name and pack size, prices, unit prices, cheaper shop."""
        return await comparer.compare(current_identity(), queries)


def _register_watch_tools(server: FastMCP, watch_list: WatchList) -> None:
    @server.tool()
    async def add_to_watch_list(
        item_id: ItemIdArg,
        query: Annotated[str, Field(description="The search text that found the item; it is re-run to check the item.")],
        shop: ShopArg = "instamart",
    ) -> dict[str, Any]:
        """Watch a product for price drops and coming back in stock."""
        return await watch_list.add(parse_shop(shop), current_identity(), item_id, query)

    @server.tool()
    async def remove_from_watch_list(watch_id: Annotated[str, Field(description="An id from list_watch_list.")]) -> dict[str, Any]:
        """Stop watching a product."""
        return await watch_list.remove(current_identity(), watch_id)

    @server.tool()
    async def list_watch_list() -> dict[str, Any]:
        """Show watched products with their last known price and stock."""
        return await watch_list.list_items(current_identity())

    @server.tool()
    async def check_watch_list() -> dict[str, Any]:
        """Re-check watched products (each at most every 15 minutes) and report back-in-stock items and price drops."""
        return await watch_list.check(current_identity())


def _register_settings_tools(server: FastMCP, http: httpx.AsyncClient) -> None:
    def settings() -> SettingsStore:
        return SettingsStore(ToolStoreClient(current_identity(), http))

    @server.tool()
    async def get_settings() -> dict[str, Any]:
        """Show the user's Cartwise settings, such as their own maximum order value (none by default)."""
        return {"max_order_value": await settings().max_order_value()}

    @server.tool()
    async def update_settings(
        max_order_value: Annotated[float, Field(description="Highest order total in rupees; 0 turns the limit off.")],
    ) -> dict[str, Any]:
        """Set the user's own maximum order value in rupees; 0 turns the limit off."""
        if max_order_value < 0:
            raise ValueError("max_order_value can't be negative; use 0 to turn the limit off.")
        limit = max_order_value or None
        await settings().save_max_order_value(limit)
        return {"max_order_value": limit}


def create_server() -> FastMCP:
    load_dotenv()
    _setup_logging()
    server = FastMCP("cartwise", host=os.getenv("MCP_HOST", "127.0.0.1"), port=int(os.getenv("MCP_PORT", "8000")))
    http = httpx.AsyncClient()
    sessions = ShopSessions(ShopAuth(http), http)
    shop_client = ShopClient(sessions, ShopConnections())
    cart = ShopCart(shop_client, http)
    _register_connection_tools(server, sessions)
    catalog = ShopCatalog(shop_client, http)
    _register_catalog_tools(server, catalog)
    _register_cart_tools(server, cart)
    _register_order_tools(server, ShopOrders(shop_client, cart, OrderGuard(), http))
    _register_compare_tools(server, PriceComparer(catalog))
    _register_watch_tools(server, WatchList(catalog, http))
    _register_settings_tools(server, http)
    return server


def main() -> None:
    # Streamable HTTP by default: the login callback needs an HTTP listener.
    create_server().run(transport=os.getenv("MCP_TRANSPORT", "streamable-http"))


if __name__ == "__main__":
    main()
