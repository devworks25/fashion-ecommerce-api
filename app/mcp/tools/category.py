"""Category tools for the MCP server."""

from fastmcp import FastMCP

from app.category import service as category_service
from app.category.schemas import CategoryCreate, CategoryListResponse, CategoryResponse
from app.mcp.tools.common import PageLimit, get_mcp_admin, register_tool_group

def list_categories(limit: PageLimit = 100, next_token: str | None = None) -> CategoryListResponse:
    """List all fashion categories (for example Men, Women, Accessories).

    Args:
        limit: Categories per page.
        next_token: Token from the previous page.

    Returns:
        CategoryListResponse: The categories.
    """
    return category_service.list_categories(limit, next_token)


def admin_create_category(category: CategoryCreate) -> CategoryResponse:
    """Create a new category. Admin only.

    Args:
        category: The category details.

    Returns:
        CategoryResponse: The created category.
    """
    get_mcp_admin()
    return category_service.create_category(category)


def register(mcp: FastMCP) -> None:
    """Register the category tools.

    Args:
        mcp: The FastMCP server.
    """
    register_tool_group(
        mcp,
        read_tools=[list_categories],
        add_tools=[admin_create_category],
    )
