"""MCP tools that reuse the domain services, so an AI agent can run every store action.

Public tools (catalog, stock) need no login. Customer tools (cart, profile,
orders) read the Okta access token from the MCP request's
``Authorization: Bearer <token>`` header, or from ``MCP_ACCESS_TOKEN`` when
the server runs over stdio, and need the customer scope. Admin tools need
the admin scope and the admin Okta group.
"""

from fastmcp import FastMCP
from fastmcp.server.dependencies import get_http_headers

from app.auth.schemas import CurrentCustomer
from app.auth.service import authenticate_token, ensure_admin_access, ensure_customer_access
from app.cart import service as cart_service
from app.cart.schemas import CartItemAdd, CartResponse
from app.category import service as category_service
from app.category.schemas import CategoryCreate, CategoryListResponse, CategoryResponse
from app.core.config import get_settings
from app.core.exceptions import AuthenticationError
from app.customer import service as customer_service
from app.customer.schemas import AddressCreate, CustomerCreate, CustomerResponse
from app.inventory import service as inventory_service
from app.inventory.schemas import StockResponse
from app.order import service as order_service
from app.order.schemas import CheckoutRequest, OrderListResponse, OrderResponse, OrderStatus
from app.product import service as product_service
from app.product.schemas import (
    ProductCreate,
    ProductFilters,
    ProductListResponse,
    ProductResponse,
    ProductSortField,
    SortDirection,
)
from app.shipping import service as shipping_service
from app.shipping.schemas import (
    PublicTrackingResponse,
    ShipmentCreate,
    ShipmentResponse,
    ShipmentStatus,
    ShippingMethod,
    ShippingQuoteResponse,
    TrackingEventCreate,
)
from app.store_config import service as store_config_service
from app.store_config.schemas import StoreRulesResponse, StoreRulesUpdate

READ_ONLY = {"readOnlyHint": True, "openWorldHint": False}
CHANGES_DATA = {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}


def get_mcp_identity() -> CurrentCustomer:
    """Find and verify the Okta token for the current MCP call.

    Returns:
        CurrentCustomer: The verified identity.

    Raises:
        AuthenticationError: If no valid token was sent.
    """
    headers = get_http_headers(include={"authorization"})
    authorization = headers.get("authorization", "")
    token = None
    if authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    if not token:
        token = get_settings().mcp_access_token
    if not token:
        raise AuthenticationError("This tool needs login. Send an Okta access token as a Bearer token.")
    return authenticate_token(token)


def get_mcp_customer() -> CurrentCustomer:
    """Verify the MCP caller has the customer scope.

    Returns:
        CurrentCustomer: The logged in customer.
    """
    return ensure_customer_access(get_mcp_identity())


def get_mcp_admin() -> CurrentCustomer:
    """Verify the MCP caller has the admin scope and is in the admin group.

    Returns:
        CurrentCustomer: The admin.
    """
    return ensure_admin_access(get_mcp_identity())


def list_categories() -> CategoryListResponse:
    """List all fashion categories (for example Men, Women, Accessories).

    Returns:
        CategoryListResponse: The categories.
    """
    return category_service.list_categories(limit=100)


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
    limit: int = 20,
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


def check_product_stock(product_id: str) -> list[StockResponse]:
    """Check how many units are in stock for every variant of a product.

    Args:
        product_id: The product id.

    Returns:
        list[StockResponse]: Stock per SKU.
    """
    return inventory_service.get_product_stock(product_id)


def view_cart() -> CartResponse:
    """Show the logged in customer's cart with prices and totals.

    Returns:
        CartResponse: The cart.
    """
    return cart_service.get_cart(get_mcp_customer().customer_id)


def add_to_cart(product_id: str, sku: str, quantity: int = 1) -> CartResponse:
    """Add a size/color variant of a product to the cart.

    Args:
        product_id: The product id.
        sku: SKU of the chosen size and color.
        quantity: Units to add (1-10).

    Returns:
        CartResponse: The updated cart.
    """
    data = CartItemAdd(product_id=product_id, sku=sku, quantity=quantity)
    return cart_service.add_item(get_mcp_customer().customer_id, data)


def update_cart_item(sku: str, quantity: int) -> CartResponse:
    """Change the quantity of an item already in the cart.

    Args:
        sku: SKU of the cart line.
        quantity: The new quantity (1-10).

    Returns:
        CartResponse: The updated cart.
    """
    return cart_service.update_item_quantity(get_mcp_customer().customer_id, sku, quantity)


def remove_from_cart(sku: str) -> CartResponse:
    """Remove an item from the cart.

    Args:
        sku: SKU of the cart line.

    Returns:
        CartResponse: The updated cart.
    """
    return cart_service.remove_item(get_mcp_customer().customer_id, sku)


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


def checkout(
    address_id: str | None = None,
    shipping_method: ShippingMethod = ShippingMethod.STANDARD,
    notes: str | None = None,
) -> OrderResponse:
    """Place an order for everything in the cart.

    Uses the saved address with ``address_id``, or the default address.

    Args:
        address_id: Id of a saved address.
        shipping_method: STANDARD or EXPRESS. Use get_shipping_options to compare.
        notes: Delivery notes.

    Returns:
        OrderResponse: The created order.
    """
    data = CheckoutRequest(address_id=address_id, shipping_method=shipping_method, notes=notes)
    return order_service.checkout(get_mcp_customer(), data)


def list_my_orders(status: OrderStatus | None = None, limit: int = 20) -> OrderListResponse:
    """List the logged in customer's orders, newest first.

    Args:
        status: Only orders with this status.
        limit: Max orders to return.

    Returns:
        OrderListResponse: The orders.
    """
    return order_service.list_orders(get_mcp_customer().customer_id, status, limit)


def get_my_order(order_id: str) -> OrderResponse:
    """Get one of the logged in customer's orders.

    Args:
        order_id: The order id.

    Returns:
        OrderResponse: The order.
    """
    return order_service.get_order(get_mcp_customer().customer_id, order_id)


def cancel_my_order(order_id: str) -> OrderResponse:
    """Cancel an order that has not shipped and return its stock.

    Args:
        order_id: The order id.

    Returns:
        OrderResponse: The cancelled order.
    """
    return order_service.cancel_order(get_mcp_customer().customer_id, order_id)


def get_shipping_options() -> ShippingQuoteResponse:
    """Show shipping methods, fees and delivery dates for the customer's cart.

    Returns:
        ShippingQuoteResponse: The shipping options.
    """
    return shipping_service.quote_cart(get_mcp_customer().customer_id)


def track_shipment(tracking_number: str) -> PublicTrackingResponse:
    """Track a shipment by tracking number. Anyone can use this.

    Args:
        tracking_number: The tracking number.

    Returns:
        PublicTrackingResponse: Status and history.
    """
    return shipping_service.track_shipment(tracking_number)


def get_my_order_shipment(order_id: str) -> ShipmentResponse:
    """Show the shipment and tracking history of one of my orders.

    Args:
        order_id: The order id.

    Returns:
        ShipmentResponse: The shipment.
    """
    return shipping_service.get_shipment_for_customer_order(get_mcp_customer().customer_id, order_id)


def admin_create_shipment(
    order_id: str,
    carrier: str | None = None,
    tracking_number: str | None = None,
) -> ShipmentResponse:
    """Ship a CONFIRMED order. The order becomes SHIPPED. Admin only.

    Args:
        order_id: The order id.
        carrier: Carrier name. Defaults to the store carrier.
        tracking_number: Carrier tracking number. Made automatically when empty.

    Returns:
        ShipmentResponse: The new shipment.
    """
    get_mcp_admin()
    data = ShipmentCreate(order_id=order_id, carrier=carrier, tracking_number=tracking_number)
    return shipping_service.create_shipment(data)


def admin_add_tracking_event(
    shipment_id: str,
    status: ShipmentStatus,
    location: str | None = None,
    description: str | None = None,
) -> ShipmentResponse:
    """Add a tracking update. DELIVERED and RETURNED also update the order. Admin only.

    Args:
        shipment_id: The shipment id.
        status: New shipment status.
        location: Where the shipment is.
        description: What happened.

    Returns:
        ShipmentResponse: The updated shipment.
    """
    get_mcp_admin()
    data = TrackingEventCreate(status=status, location=location, description=description)
    return shipping_service.add_tracking_event(shipment_id, data)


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


def admin_create_category(category: CategoryCreate) -> CategoryResponse:
    """Create a new category. Admin only.

    Args:
        category: The category details.

    Returns:
        CategoryResponse: The created category.
    """
    get_mcp_admin()
    return category_service.create_category(category)


def admin_create_product(product: ProductCreate) -> ProductResponse:
    """Create a product with its variants and starting stock. Admin only.

    Args:
        product: The product details.

    Returns:
        ProductResponse: The created product.
    """
    get_mcp_admin()
    return product_service.create_product(product)


def admin_restock(sku: str, quantity: int) -> StockResponse:
    """Add units to a SKU. Admin only.

    Args:
        sku: The SKU.
        quantity: Units to add.

    Returns:
        StockResponse: The stock after restocking.
    """
    get_mcp_admin()
    return inventory_service.restock(sku, quantity)


def admin_update_order_status(order_id: str, status: OrderStatus) -> OrderResponse:
    """Confirm or cancel any order. Shipping statuses use the shipment tools. Admin only.

    Args:
        order_id: The order id.
        status: The new status.

    Returns:
        OrderResponse: The updated order.
    """
    get_mcp_admin()
    return order_service.update_order_status(order_id, status)


def register_tools(mcp: FastMCP) -> None:
    """Register every store tool on the MCP server.

    Args:
        mcp: The FastMCP server.
    """
    read_tools = [list_categories, search_products, get_product, check_product_stock, view_cart,
                  get_my_profile, list_my_orders, get_my_order, get_shipping_options, track_shipment,
                  get_my_order_shipment, get_store_rules]
    write_tools = [add_to_cart, update_cart_item, remove_from_cart, create_my_profile, add_shipping_address,
                   checkout, cancel_my_order, admin_create_category, admin_create_product, admin_restock,
                   admin_update_order_status, admin_create_shipment, admin_add_tracking_event,
                   admin_update_store_rules]

    for tool_function in read_tools:
        mcp.tool(tool_function, annotations=READ_ONLY)
    for tool_function in write_tools:
        mcp.tool(tool_function, annotations=CHANGES_DATA)
