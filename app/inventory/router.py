"""Inventory endpoints mounted at /api/v1/inventory."""

from fastapi import APIRouter, Depends

from app.auth.dependencies import require_admin
from app.inventory import service
from app.inventory.schemas import RestockRequest, SetStockRequest, StockCheckRequest, StockCheckResponse, StockResponse

router = APIRouter()


@router.post("/check", response_model=StockCheckResponse, summary="Check stock for many SKUs")
def check_stock(request: StockCheckRequest):
    """Check whether the requested quantities are in stock.

    Args:
        request: SKUs and quantities.

    Returns:
        StockCheckResponse: Availability per SKU.
    """
    return service.check_availability(request.items)


@router.get("/product/{product_id}", response_model=list[StockResponse], summary="Stock for a product")
def get_product_stock(product_id: str):
    """Return stock for every variant of a product.

    Args:
        product_id: The product id.

    Returns:
        list[StockResponse]: Stock per SKU.
    """
    return service.get_product_stock(product_id)


@router.get("/{sku}", response_model=StockResponse, summary="Stock for a SKU")
def get_stock(sku: str):
    """Return stock for one SKU.

    Args:
        sku: The SKU.

    Returns:
        StockResponse: The stock.
    """
    return service.get_stock(sku)


@router.post(
    "/{sku}/restock",
    response_model=StockResponse,
    summary="Restock a SKU (admin)",
    dependencies=[Depends(require_admin)],
)
def restock(sku: str, request: RestockRequest):
    """Add units to a SKU. Admin only.

    Args:
        sku: The SKU.
        request: Units to add.

    Returns:
        StockResponse: The stock after restocking.
    """
    return service.restock(sku, request.quantity)


@router.put(
    "/{sku}",
    response_model=StockResponse,
    summary="Set stock level (admin)",
    dependencies=[Depends(require_admin)],
)
def set_stock(sku: str, request: SetStockRequest):
    """Set the exact stock of a SKU. Admin only.

    Args:
        sku: The SKU.
        request: The new stock level.

    Returns:
        StockResponse: The stock after the change.
    """
    return service.set_stock_level(sku, request.quantity)
