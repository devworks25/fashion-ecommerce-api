"""Product endpoints mounted at /api/v1/products."""

from fastapi import APIRouter, Depends, Query, status

from app.auth.dependencies import require_admin
from app.product import service
from app.product.schemas import (
    ProductCreate,
    ProductFilters,
    ProductListResponse,
    ProductResponse,
    ProductSortField,
    ProductUpdate,
    SortDirection,
    VariantCreate,
)

router = APIRouter()


@router.get("", response_model=ProductListResponse, summary="List, filter and search products")
def list_products(
    category_id: str | None = Query(None, description="Only products in this category (fast, uses GSI)."),
    size: str | None = Query(None, examples=["M"]),
    color: str | None = Query(None, examples=["Black"]),
    brand: str | None = None,
    min_price: float | None = Query(None, ge=0),
    max_price: float | None = Query(None, ge=0),
    search: str | None = Query(None, max_length=100, description="Text search in name, brand, tags."),
    sort_by: ProductSortField = Query(ProductSortField.price, description="Used when category_id is set."),
    sort_direction: SortDirection = SortDirection.asc,
    limit: int = Query(20, ge=1, le=100),
    next_token: str | None = None,
):
    """Return products that match the filters.

    Args:
        category_id: Category filter.
        size: Size filter.
        color: Color filter.
        brand: Brand filter.
        min_price: Lowest price.
        max_price: Highest price.
        search: Free text search.
        sort_by: Sort field (price or created_at).
        sort_direction: asc or desc.
        limit: Page size.
        next_token: Token for the next page.

    Returns:
        ProductListResponse: Products and the next page token.
    """
    filters = ProductFilters(
        category_id=category_id,
        size=size,
        color=color,
        brand=brand,
        min_price=min_price,
        max_price=max_price,
        search=search,
        sort_by=sort_by,
        sort_direction=sort_direction,
        limit=limit,
        next_token=next_token,
    )
    return service.list_products(filters)


@router.get("/{product_id}", response_model=ProductResponse, summary="Get product")
def get_product(product_id: str):
    """Return one product with all its variants.

    Args:
        product_id: The product id.

    Returns:
        ProductResponse: The product.
    """
    return service.get_product(product_id)


@router.post(
    "",
    response_model=ProductResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create product (admin)",
    dependencies=[Depends(require_admin)],
)
def create_product(data: ProductCreate):
    """Create a product with its variants and starting stock. Admin only.

    Args:
        data: The product details.

    Returns:
        ProductResponse: The created product.
    """
    return service.create_product(data)


@router.patch(
    "/{product_id}",
    response_model=ProductResponse,
    summary="Update product (admin)",
    dependencies=[Depends(require_admin)],
)
def update_product(product_id: str, data: ProductUpdate):
    """Update a product. Admin only.

    Args:
        product_id: The product id.
        data: The fields to change.

    Returns:
        ProductResponse: The updated product.
    """
    return service.update_product(product_id, data)


@router.post(
    "/{product_id}/variants",
    response_model=ProductResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add a size/color variant (admin)",
    dependencies=[Depends(require_admin)],
)
def add_variant(product_id: str, data: VariantCreate):
    """Add a new variant to a product. Admin only.

    Args:
        product_id: The product id.
        data: The new variant.

    Returns:
        ProductResponse: The product with the new variant.
    """
    return service.add_variant(product_id, data)


@router.delete(
    "/{product_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete product (admin)",
    dependencies=[Depends(require_admin)],
)
def delete_product(product_id: str):
    """Delete a product and its stock records. Admin only.

    Args:
        product_id: The product id.
    """
    service.delete_product(product_id)
