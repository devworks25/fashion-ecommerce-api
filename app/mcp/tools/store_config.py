"""Store rule tools for the MCP server."""

from fastmcp import FastMCP

from app.mcp.tools.common import get_mcp_admin, register_tool_group
from app.store_config import service as store_config_service
from app.store_config.schemas import StoreRulesResponse, StoreRulesUpdate

def get_store_rules() -> StoreRulesResponse:
    """Show store rules: currency, shipping fees, free shipping threshold, delivery days, cart limit.

    Returns:
        StoreRulesResponse: The current rules.
    """
    return store_config_service.get_store_rules()


def admin_update_store_rules(changes: StoreRulesUpdate) -> StoreRulesResponse:
    """Change store rules, for example the shipping fee. Only sent fields change. Admin only.

    Args:
        changes: The rules to change.

    Returns:
        StoreRulesResponse: The rules after the change.
    """
    admin = get_mcp_admin()
    return store_config_service.update_store_rules(changes, admin.customer_id)


def register(mcp: FastMCP) -> None:
    """Register the store rule tools.

    Args:
        mcp: The FastMCP server.
    """
    register_tool_group(
        mcp,
        read_tools=[get_store_rules],
        change_tools=[admin_update_store_rules],
    )
