"""FastAPI app: registers every domain router under /api/v1 and mounts the MCP server at /mcp."""

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.auth.admin_router import router as admin_auth_router
from app.auth.router import router as auth_router
from app.cart.router import router as cart_router
from app.category.router import router as category_router
from app.core.config import get_settings
from app.core.exceptions import register_exception_handlers
from app.customer.router import router as customer_router
from app.inventory.router import router as inventory_router
from app.mcp.server import build_mcp_http_app
from app.order.router import router as order_router
from app.product.router import router as product_router
from app.shipping.router import router as shipping_router
from app.store_config.router import router as store_config_router

API_PREFIX = "/api/v1"

OPENAPI_TAGS = [
    {"name": "Auth", "description": "Okta login with PKCE, token exchange and refresh."},
    {"name": "Store Config", "description": "Store rules: currency, shipping fees, delivery days, cart limit."},
    {"name": "Categories", "description": "Fashion categories such as Men, Women and Accessories."},
    {"name": "Products", "description": "Products, size/color variants, filtering and search."},
    {"name": "Customers", "description": "Customer profiles and shipping addresses."},
    {"name": "Cart", "description": "Shopping cart for the logged in customer."},
    {"name": "Inventory", "description": "Stock per SKU, stock checks and restocking."},
    {"name": "Orders", "description": "Checkout, order history and cancellation."},
    {"name": "Shipping", "description": "Shipping rates, shipments and tracking."},
    {"name": "System", "description": "Health check."},
]


def create_app() -> FastAPI:
    """Build the FastAPI application.

    Returns:
        FastAPI: The configured app with all routers and the MCP server.
    """
    settings = get_settings()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    mcp_app = build_mcp_http_app()
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="Fashion e-commerce backend on FastAPI + DynamoDB with Okta PKCE auth and MCP tools.",
        openapi_tags=OPENAPI_TAGS,
        lifespan=mcp_app.lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    register_exception_handlers(app)

    app.include_router(auth_router, prefix=f"{API_PREFIX}/auth", tags=["Auth"])
    app.include_router(admin_auth_router, prefix=f"{API_PREFIX}/admin", tags=["Admin Auth"])
    app.include_router(store_config_router, prefix=f"{API_PREFIX}/store-config", tags=["Store Config"])
    app.include_router(category_router, prefix=f"{API_PREFIX}/categories", tags=["Categories"])
    app.include_router(product_router, prefix=f"{API_PREFIX}/products", tags=["Products"])
    app.include_router(customer_router, prefix=f"{API_PREFIX}/customers", tags=["Customers"])
    app.include_router(cart_router, prefix=f"{API_PREFIX}/cart", tags=["Cart"])
    app.include_router(inventory_router, prefix=f"{API_PREFIX}/inventory", tags=["Inventory"])
    app.include_router(order_router, prefix=f"{API_PREFIX}/orders", tags=["Orders"])
    app.include_router(shipping_router, prefix=f"{API_PREFIX}/shipping", tags=["Shipping"])

    app.add_api_route("/health", health_check, methods=["GET"], tags=["System"], summary="Health check")
    app.mount("/mcp", mcp_app)
    return app


def health_check() -> dict:
    """Report that the API is running.

    Returns:
        dict: Status and version.
    """
    settings = get_settings()
    return {"status": "ok", "version": settings.app_version, "environment": settings.environment}


app = create_app()
