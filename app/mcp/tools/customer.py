"""Customer profile tools for the MCP server."""

from fastmcp import FastMCP

from app.customer import service as customer_service
from app.customer.schemas import AddressCreate, CustomerCreate, CustomerResponse
from app.mcp.tools.common import get_mcp_customer, register_tool_group

def get_my_profile() -> CustomerResponse:
    """Show the logged in customer's profile and saved addresses.

    Returns:
        CustomerResponse: The profile.
    """
    return customer_service.get_customer(get_mcp_customer().customer_id)


def create_my_profile(first_name: str, last_name: str, phone: str | None = None) -> CustomerResponse:
    """Create the store profile for the logged in customer.

    Args:
        first_name: First name.
        last_name: Last name.
        phone: Phone number.

    Returns:
        CustomerResponse: The new profile.
    """
    data = CustomerCreate(first_name=first_name, last_name=last_name, phone=phone)
    return customer_service.register_customer(get_mcp_customer(), data)


def add_shipping_address(address: AddressCreate) -> CustomerResponse:
    """Save a new shipping address for the logged in customer.

    Args:
        address: The address details.

    Returns:
        CustomerResponse: The updated profile.
    """
    return customer_service.add_address(get_mcp_customer().customer_id, address)


def register(mcp: FastMCP) -> None:
    """Register the customer profile tools.

    Args:
        mcp: The FastMCP server.
    """
    register_tool_group(
        mcp,
        read_tools=[get_my_profile],
        add_tools=[create_my_profile, add_shipping_address],
    )
