"""Product tools for the MCP server."""

from fastmcp import FastMCP

from app.mcp.tools.common import PageLimit, get_mcp_admin, register_tool_group
from app.product import service as product_service
from app.product.schemas import (
    ProductCreate,
    ProductFilters,
    ProductListResponse,
    ProductResponse,
    ProductSortField,
    SortDirection,
)

def list_products(limit: PageLimit = 10, next_token: str | None = None) -> ProductListResponse:
    """List all products, one page at a time.

    To get the next page, call again with the ``next_token`` of the last answer.
    There are no more products when ``next_token`` is empty.

    Args:
        limit: Products per page (1-100).
        next_token: Token from the previous page.

    Returns:
        ProductListResponse: One page of products and the token for the next page.
    """
    filters = ProductFilters(limit=limit, next_token=next_token)
    return product_service.list_products(filters)


def search_products(
    category_id: str | None = None,
    size: str | None = None,
    color: str | None = None,
    brand: str | None = None,
    min_price: float | None = None,
    max_price: float | None = None,
    search: str | None = None,
    sort_by: ProductSortField = ProductSortField.price,
    sort_direction: SortDirection = SortDirection.asc,
    limit: PageLimit = 20,
    next_token: str | None = None,
) -> ProductListResponse:
    """Search the catalog by text, category, size, color, brand and price.

    Args:
        category_id: Only products in this category.
        size: Size that must be available, for example "M".
        color: Color that must be available, for example "Black".
        brand: Brand name.
        min_price: Lowest price.
        max_price: Highest price.
        search: Words to look for in name, brand and tags.
        sort_by: "price" or "created_at" (when category_id is set).
        sort_direction: "asc" or "desc".
        limit: Max products to return (1-100).
        next_token: Token from a previous call to get the next page.

    Returns:
        ProductListResponse: Matching products.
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
    return product_service.list_products(filters)


def get_product(product_id: str) -> ProductResponse:
    """Get one product with its sizes, colors and SKUs.

    Args:
        product_id: The product id.

    Returns:
        ProductResponse: The product.
    """
    return product_service.get_product(product_id)


def admin_create_product(product: ProductCreate) -> ProductResponse:
    """Create a product with its variants and starting stock. Admin only.

    Args:
        product: The product details.

    Returns:
        ProductResponse: The created product.
    """
    get_mcp_admin()
    return product_service.create_product(product)


def register(mcp: FastMCP) -> None:
    """Register the product tools.

    Args:
        mcp: The FastMCP server.
    """
    register_tool_group(
        mcp,
        read_tools=[list_products, search_products, get_product],
        add_tools=[admin_create_product],
    )
