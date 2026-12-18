"""Pydantic models for checkout and orders."""

from enum import Enum

from pydantic import BaseModel, Field

from app.customer.schemas import AddressBase
from app.shipping.schemas import ShippingMethod


class OrderStatus(str, Enum):
    """Life cycle of an order."""

    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    SHIPPED = "SHIPPED"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"
    RETURNED = "RETURNED"


class CheckoutRequest(BaseModel):
    """Checkout options. When no address is given, the default saved address is used."""

    address_id: str | None = Field(default=None, description="Id of a saved address.")
    shipping_address: AddressBase | None = Field(default=None, description="Ship to a new address instead.")
    shipping_method: ShippingMethod = Field(default=ShippingMethod.STANDARD, description="STANDARD or EXPRESS.")
    notes: str | None = Field(default=None, max_length=500, examples=["Please gift wrap"])


class OrderItem(BaseModel):
    """One line of an order with the price paid."""

    product_id: str
    sku: str
    name: str
    size: str
    color: str
    image_url: str | None = None
    unit_price: float
    quantity: int
    line_total: float


class OrderResponse(BaseModel):
    """An order as returned by the API."""

    order_id: str
    customer_id: str
    order_status: OrderStatus
    order_date: str
    items: list[OrderItem]
    item_count: int
    subtotal: float
    shipping_fee: float
    total: float
    currency: str
    shipping_address: AddressBase
    shipping_method: ShippingMethod | None = None
    estimated_delivery_date: str | None = None
    shipment_id: str | None = None
    tracking_number: str | None = None
    notes: str | None = None
    created_at: str
    updated_at: str


class OrderListResponse(BaseModel):
    """A page of orders, newest first."""

    items: list[OrderResponse]
    next_token: str | None = None


class OrderStatusUpdate(BaseModel):
    """New status for an order (admin)."""

    status: OrderStatus
