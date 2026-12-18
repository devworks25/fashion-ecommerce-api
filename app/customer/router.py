"""Customer profile and address endpoints mounted at /api/v1/customers."""

from fastapi import APIRouter, Depends, status

from app.auth.dependencies import get_current_customer, require_admin
from app.auth.schemas import CurrentCustomer
from app.customer import service
from app.customer.schemas import (
    AddressCreate,
    AddressResponse,
    AddressUpdate,
    CustomerCreate,
    CustomerResponse,
    CustomerUpdate,
)

router = APIRouter()


@router.post("/me", response_model=CustomerResponse, status_code=status.HTTP_201_CREATED, summary="Create my profile")
def register_customer(data: CustomerCreate, current: CurrentCustomer = Depends(get_current_customer)):
    """Create the store profile for the logged in Okta user.

    Args:
        data: Profile details.
        current: The logged in customer.

    Returns:
        CustomerResponse: The new profile.
    """
    return service.register_customer(current, data)


@router.get("/me", response_model=CustomerResponse, summary="Get my profile")
def get_my_profile(current: CurrentCustomer = Depends(get_current_customer)):
    """Return the profile of the logged in customer.

    Args:
        current: The logged in customer.

    Returns:
        CustomerResponse: The profile.
    """
    return service.get_customer(current.customer_id)


@router.patch("/me", response_model=CustomerResponse, summary="Update my profile")
def update_my_profile(data: CustomerUpdate, current: CurrentCustomer = Depends(get_current_customer)):
    """Update the profile of the logged in customer.

    Args:
        data: The fields to change.
        current: The logged in customer.

    Returns:
        CustomerResponse: The updated profile.
    """
    return service.update_customer(current.customer_id, data)


@router.get("/me/addresses", response_model=list[AddressResponse], summary="List my addresses")
def list_my_addresses(current: CurrentCustomer = Depends(get_current_customer)):
    """Return the saved addresses of the logged in customer.

    Args:
        current: The logged in customer.

    Returns:
        list[AddressResponse]: The addresses.
    """
    return service.list_addresses(current.customer_id)


@router.post(
    "/me/addresses",
    response_model=CustomerResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add an address",
)
def add_address(data: AddressCreate, current: CurrentCustomer = Depends(get_current_customer)):
    """Add a shipping address.

    Args:
        data: The address.
        current: The logged in customer.

    Returns:
        CustomerResponse: The updated profile.
    """
    return service.add_address(current.customer_id, data)


@router.patch("/me/addresses/{address_id}", response_model=CustomerResponse, summary="Update an address")
def update_address(address_id: str, data: AddressUpdate, current: CurrentCustomer = Depends(get_current_customer)):
    """Change a saved address.

    Args:
        address_id: The address id.
        data: The fields to change.
        current: The logged in customer.

    Returns:
        CustomerResponse: The updated profile.
    """
    return service.update_address(current.customer_id, address_id, data)


@router.delete("/me/addresses/{address_id}", response_model=CustomerResponse, summary="Delete an address")
def delete_address(address_id: str, current: CurrentCustomer = Depends(get_current_customer)):
    """Remove a saved address.

    Args:
        address_id: The address id.
        current: The logged in customer.

    Returns:
        CustomerResponse: The updated profile.
    """
    return service.delete_address(current.customer_id, address_id)


@router.get(
    "/{customer_id}",
    response_model=CustomerResponse,
    summary="Get any customer (admin)",
    dependencies=[Depends(require_admin)],
)
def get_customer(customer_id: str):
    """Return any customer profile. Admin only.

    Args:
        customer_id: The Okta user id.

    Returns:
        CustomerResponse: The profile.
    """
    return service.get_customer(customer_id)
