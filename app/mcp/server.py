"""FastMCP server for the Fashion Store.

Over HTTP it is mounted inside the FastAPI app at ``/mcp`` (see app/main.py).
For local MCP clients that use stdio, run:  python -m app.mcp.server
"""

from fastmcp import FastMCP

from app.mcp.tools import register_tools

SERVER_INSTRUCTIONS = (
    "Tools for a fashion e-commerce store. Use search_products and get_product to find items and "
    "their SKUs (one SKU per size/color). Cart, profile and order tools act for the logged in customer. "
    "Always confirm the cart total with the user before calling checkout."
)


def create_mcp_server() -> FastMCP:
    """Create the MCP server and register all store tools.

    Returns:
        FastMCP: The configured server.
    """
    server = FastMCP(name="Fashion Store", instructions=SERVER_INSTRUCTIONS)
    register_tools(server)
    return server


mcp = create_mcp_server()


def build_mcp_http_app():
    """Build the ASGI app that serves MCP over streamable HTTP.

    Returns:
        StarletteWithLifespan: App to mount in FastAPI. Its lifespan must be
        passed to the FastAPI app.
    """
    return mcp.http_app(path="/")


if __name__ == "__main__":
    mcp.run()
