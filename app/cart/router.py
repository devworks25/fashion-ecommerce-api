"""Cart endpoints mounted at /api/v1/cart. All routes need a logged in customer."""

from fastapi import APIRouter, Depends, status

from app.auth.dependencies import get_current_customer
from app.auth.schemas import CurrentCustomer
from app.cart import service
from app.cart.schemas import CartItemAdd, CartItemUpdate, CartResponse

router = APIRouter()


@router.get("", response_model=CartResponse, summary="View my cart")
def view_cart(current: CurrentCustomer = Depends(get_current_customer)):
    """Return the cart with current prices, stock and totals.

    Args:
        current: The logged in customer.

    Returns:
        CartResponse: The cart.
    """
    return service.get_cart(current.customer_id)


@router.post("/items", response_model=CartResponse, status_code=status.HTTP_201_CREATED, summary="Add item to cart")
def add_item(data: CartItemAdd, current: CurrentCustomer = Depends(get_current_customer)):
    """Add a size/color variant to the cart.

    Args:
        data: Product, SKU and quantity.
        current: The logged in customer.

    Returns:
        CartResponse: The updated cart.
    """
    return service.add_item(current.customer_id, data)


@router.patch("/items/{sku}", response_model=CartResponse, summary="Change item quantity")
def update_item(sku: str, data: CartItemUpdate, current: CurrentCustomer = Depends(get_current_customer)):
    """Set the quantity of a cart line.

    Args:
        sku: The SKU of the line.
        data: The new quantity.
        current: The logged in customer.

    Returns:
        CartResponse: The updated cart.
    """
    return service.update_item_quantity(current.customer_id, sku, data.quantity)


@router.delete("/items/{sku}", response_model=CartResponse, summary="Remove item from cart")
def remove_item(sku: str, current: CurrentCustomer = Depends(get_current_customer)):
    """Remove a line from the cart.

    Args:
        sku: The SKU of the line.
        current: The logged in customer.

    Returns:
        CartResponse: The updated cart.
    """
    return service.remove_item(current.customer_id, sku)


@router.delete("", response_model=CartResponse, summary="Empty my cart")
def clear_cart(current: CurrentCustomer = Depends(get_current_customer)):
    """Remove every line from the cart.

    Args:
        current: The logged in customer.

    Returns:
        CartResponse: The empty cart.
    """
    return service.clear_cart(current.customer_id)
