"""Category tools for the MCP server."""

from fastmcp import FastMCP

from app.category import service as category_service
from app.category.schemas import CategoryCreate, CategoryListResponse, CategoryResponse
from app.mcp.tools.common import get_mcp_admin, register_tool_group

def list_categories() -> CategoryListResponse:
    """List all fashion categories (for example Men, Women, Accessories).

    Returns:
        CategoryListResponse: The categories.
    """
    return category_service.list_categories(limit=100)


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
