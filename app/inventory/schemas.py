"""Pydantic models for stock levels per SKU."""

from pydantic import BaseModel, Field


class StockResponse(BaseModel):
    """Current stock of one SKU."""

    sku: str
    product_id: str
    quantity_available: int
    in_stock: bool
    updated_at: str


class RestockRequest(BaseModel):
    """Add units to a SKU."""

    quantity: int = Field(gt=0, le=100000, description="Units to add.")


class SetStockRequest(BaseModel):
    """Set the exact stock of a SKU, for example after a stock count."""

    quantity: int = Field(ge=0, le=100000)


class StockCheckItem(BaseModel):
    """One SKU and the quantity that is needed."""

    sku: str
    quantity: int = Field(gt=0, le=100)


class StockCheckRequest(BaseModel):
    """A list of SKUs to check."""

    items: list[StockCheckItem] = Field(min_length=1, max_length=100)


class StockCheckResult(BaseModel):
    """Availability of one SKU."""

    sku: str
    requested: int
    available: int
    is_available: bool


class StockCheckResponse(BaseModel):
    """Availability of all requested SKUs."""

    all_available: bool
    items: list[StockCheckResult]
