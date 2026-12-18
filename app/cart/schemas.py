"""Pydantic models for the shopping cart."""

from pydantic import BaseModel, Field


class CartItemAdd(BaseModel):
    """A product variant to add to the cart."""

    product_id: str
    sku: str = Field(description="SKU of the chosen size/color variant.")
    quantity: int = Field(default=1, ge=1, le=10)


class CartItemUpdate(BaseModel):
    """New quantity for a cart line."""

    quantity: int = Field(ge=1, le=10)


class CartItemResponse(BaseModel):
    """One line in the cart, priced with the current product price."""

    sku: str
    product_id: str
    name: str
    size: str
    color: str
    image_url: str | None = None
    unit_price: float
    quantity: int
    line_total: float
    is_available: bool = Field(description="False when the product was removed or is out of stock.")
    available_quantity: int
    added_at: str


class CartResponse(BaseModel):
    """The whole cart with totals."""

    customer_id: str
    items: list[CartItemResponse]
    item_count: int
    subtotal: float
    currency: str
    can_checkout: bool
