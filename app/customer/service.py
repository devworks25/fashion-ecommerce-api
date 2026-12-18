"""Business rules for customer registration, profiles and addresses."""

from app.auth.schemas import CurrentCustomer
from app.core.database import generate_id, utc_now_iso
from app.core.exceptions import BadRequestError, ConflictError, NotFoundError
from app.customer import repository
from app.customer.schemas import (
    AddressCreate,
    AddressResponse,
    AddressUpdate,
    CustomerCreate,
    CustomerResponse,
    CustomerUpdate,
)

MAX_ADDRESSES = 10


def build_customer_response(item: dict) -> CustomerResponse:
    """Convert a customer record into the API model.

    Args:
        item: The customer record from DynamoDB.

    Returns:
        CustomerResponse: The profile as returned by the API.
    """
    return CustomerResponse(**item)


def register_customer(current: CurrentCustomer, data: CustomerCreate) -> CustomerResponse:
    """Create the store profile for the logged in Okta user.

    Args:
        current: The logged in customer from the token.
        data: Profile details.

    Returns:
        CustomerResponse: The new profile.

    Raises:
        BadRequestError: If no email is known.
        ConflictError: If the profile or email already exists.
    """
    email = data.email or current.email
    if not email:
        raise BadRequestError("Email is required because the Okta token has no email claim.")
    email = str(email).lower()

    existing = repository.find_customer_by_email(email)
    if existing and existing["customer_id"] != current.customer_id:
        raise ConflictError("This email is already linked to another customer.")

    now = utc_now_iso()
    item = data.model_dump()
    item.update(
        {
            "customer_id": current.customer_id,
            "email": email,
            "addresses": [],
            "created_at": now,
            "updated_at": now,
        }
    )
    repository.insert_customer(item)
    return build_customer_response(item)


def find_customer_record(customer_id: str) -> dict:
    """Read a customer record or fail.

    Args:
        customer_id: The Okta user id.

    Returns:
        dict: The customer record.

    Raises:
        NotFoundError: If the profile does not exist.
    """
    item = repository.find_customer_by_id(customer_id)
    if item is None:
        raise NotFoundError("Customer profile was not found. Create it with POST /api/v1/customers/me.")
    return item


def get_customer(customer_id: str) -> CustomerResponse:
    """Return a customer profile.

    Args:
        customer_id: The Okta user id.

    Returns:
        CustomerResponse: The profile.
    """
    return build_customer_response(find_customer_record(customer_id))


def update_customer(customer_id: str, data: CustomerUpdate) -> CustomerResponse:
    """Update a customer profile with the fields that were sent.

    Args:
        customer_id: The Okta user id.
        data: The fields to change.

    Returns:
        CustomerResponse: The updated profile.
    """
    fields = data.model_dump(exclude_unset=True)
    if not fields:
        return get_customer(customer_id)
    for required_field in ["first_name", "last_name"]:
        if required_field in fields and fields[required_field] is None:
            raise BadRequestError(f"{required_field} cannot be empty.")
    fields["updated_at"] = utc_now_iso()
    item = repository.update_customer_fields(customer_id, fields)
    return build_customer_response(item)


def save_address_list(customer: dict, addresses: list[dict]) -> CustomerResponse:
    """Save the full address list with optimistic locking.

    Args:
        customer: The customer record as it was read.
        addresses: The new address list.

    Returns:
        CustomerResponse: The updated profile.
    """
    fields = {"addresses": addresses, "updated_at": utc_now_iso()}
    item = repository.update_customer_fields(customer["customer_id"], fields, customer["updated_at"])
    return build_customer_response(item)


def make_only_default(addresses: list[dict], address_id: str) -> None:
    """Mark one address as the default and clear the flag on the others.

    Args:
        addresses: The address list, changed in place.
        address_id: The address that becomes the default.
    """
    for address in addresses:
        address["is_default"] = address["address_id"] == address_id


def list_addresses(customer_id: str) -> list[AddressResponse]:
    """Return all saved addresses of a customer.

    Args:
        customer_id: The Okta user id.

    Returns:
        list[AddressResponse]: The addresses.
    """
    return get_customer(customer_id).addresses


def get_address(customer_id: str, address_id: str) -> AddressResponse:
    """Return one saved address.

    Args:
        customer_id: The Okta user id.
        address_id: The address id.

    Returns:
        AddressResponse: The address.

    Raises:
        NotFoundError: If the address does not exist.
    """
    for address in list_addresses(customer_id):
        if address.address_id == address_id:
            return address
    raise NotFoundError(f"Address {address_id} was not found.")


def get_default_address(customer_id: str) -> AddressResponse | None:
    """Return the default address, or the first one if none is marked.

    Args:
        customer_id: The Okta user id.

    Returns:
        AddressResponse | None: The default address, or None if there are none.
    """
    addresses = list_addresses(customer_id)
    for address in addresses:
        if address.is_default:
            return address
    if addresses:
        return addresses[0]
    return None


def add_address(customer_id: str, data: AddressCreate) -> CustomerResponse:
    """Add a shipping address. The first address becomes the default.

    Args:
        customer_id: The Okta user id.
        data: The address.

    Returns:
        CustomerResponse: The updated profile.
    """
    customer = find_customer_record(customer_id)
    addresses = list(customer.get("addresses", []))
    if len(addresses) >= MAX_ADDRESSES:
        raise BadRequestError(f"You can save up to {MAX_ADDRESSES} addresses.")

    new_address = data.model_dump()
    new_address["address_id"] = generate_id()
    addresses.append(new_address)
    if data.is_default or len(addresses) == 1:
        make_only_default(addresses, new_address["address_id"])
    return save_address_list(customer, addresses)


def update_address(customer_id: str, address_id: str, data: AddressUpdate) -> CustomerResponse:
    """Change a saved address.

    Args:
        customer_id: The Okta user id.
        address_id: The address id.
        data: The fields to change.

    Returns:
        CustomerResponse: The updated profile.

    Raises:
        NotFoundError: If the address does not exist.
    """
    customer = find_customer_record(customer_id)
    addresses = list(customer.get("addresses", []))
    changes = data.model_dump(exclude_unset=True)

    target = None
    for address in addresses:
        if address["address_id"] == address_id:
            target = address
    if target is None:
        raise NotFoundError(f"Address {address_id} was not found.")

    make_default = changes.pop("is_default", None)
    for field_name, value in changes.items():
        if value is None and field_name != "line2":
            raise BadRequestError(f"{field_name} cannot be empty.")
        target[field_name] = value
    if make_default:
        make_only_default(addresses, address_id)
    return save_address_list(customer, addresses)


def delete_address(customer_id: str, address_id: str) -> CustomerResponse:
    """Remove a saved address. If it was the default, the first one left becomes default.

    Args:
        customer_id: The Okta user id.
        address_id: The address id.

    Returns:
        CustomerResponse: The updated profile.

    Raises:
        NotFoundError: If the address does not exist.
    """
    customer = find_customer_record(customer_id)
    remaining = []
    removed = None
    for address in customer.get("addresses", []):
        if address["address_id"] == address_id:
            removed = address
        else:
            remaining.append(address)
    if removed is None:
        raise NotFoundError(f"Address {address_id} was not found.")

    if removed.get("is_default") and remaining:
        make_only_default(remaining, remaining[0]["address_id"])
    return save_address_list(customer, remaining)


def build_names_from_claims(id_claims: dict, email: str) -> tuple[str, str]:
    """Pick first and last name from the Okta ID token claims.

    Falls back to the full ``name`` claim, then to the part of the email
    before the @, so a profile can always be created.

    Args:
        id_claims: Claims from the Okta ID token (may be empty).
        email: The customer's email.

    Returns:
        tuple[str, str]: First name and last name.
    """
    first_name = id_claims.get("given_name")
    last_name = id_claims.get("family_name")

    if not first_name:
        full_name = str(id_claims.get("name") or "").strip()
        if full_name:
            name_parts = full_name.split(" ", 1)
            first_name = name_parts[0]
            if not last_name and len(name_parts) > 1:
                last_name = name_parts[1]

    if not first_name:
        first_name = email.split("@")[0]
    if not last_name:
        last_name = "-"
    return first_name[:60], last_name[:60]


def get_or_create_customer(current: CurrentCustomer, id_claims: dict) -> tuple[CustomerResponse | None, bool]:
    """Return the customer's profile, creating it on first login.

    Args:
        current: The logged in customer from the access token.
        id_claims: Claims from the Okta ID token, used for the name and email.

    Returns:
        tuple[CustomerResponse | None, bool]: The profile (None when no email
        is known) and True when the profile was created now.
    """
    item = repository.find_customer_by_id(current.customer_id)
    if item is not None:
        return build_customer_response(item), False

    email = current.email or id_claims.get("email")
    if not email:
        return None, False

    first_name, last_name = build_names_from_claims(id_claims, email)
    data = CustomerCreate(first_name=first_name, last_name=last_name, email=email)
    try:
        profile = register_customer(current, data)
    except ConflictError:
        item = repository.find_customer_by_id(current.customer_id)
        if item is None:
            raise
        return build_customer_response(item), False
    return profile, True
