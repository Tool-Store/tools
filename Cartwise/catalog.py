"""Shop-neutral shapes for addresses and products; every shop adapter returns these."""

from dataclasses import dataclass
from typing import Any

# A shop MCP tool name and its arguments, built by a shop adapter.
ToolCall = tuple[str, dict[str, Any]]


@dataclass(frozen=True)
class Address:
    id: str
    label: str
    line: str


@dataclass(frozen=True)
class ChosenAddress:
    """What Cartwise keeps about the user's delivery choice: the shop's address id and its label, never the street."""

    id: str
    label: str


@dataclass(frozen=True)
class Variant:
    item_id: str
    sku_id: str | None
    size: str
    mrp: float
    price: float
    unit_price: str
    in_stock: bool
    max_quantity: int | None


@dataclass(frozen=True)
class Product:
    product_id: str
    name: str
    brand: str
    variants: tuple[Variant, ...]


@dataclass(frozen=True)
class SearchResult:
    products: tuple[Product, ...]
    similar_products: tuple[Product, ...]


@dataclass(frozen=True)
class CartItem:
    item_id: str
    sku_id: str | None
    name: str
    size: str
    quantity: int
    mrp: float
    price: float
    in_stock: bool
    max_quantity: int | None


@dataclass(frozen=True)
class CartLine:
    """One item and quantity Cartwise asks the shop to keep in the cart."""

    item_id: str
    sku_id: str | None
    quantity: int


@dataclass(frozen=True)
class BillLine:
    label: str
    value: str
    note: str | None


@dataclass(frozen=True)
class Cart:
    items: tuple[CartItem, ...]
    bill: tuple[BillLine, ...]
    to_pay: str
    to_pay_amount: float
