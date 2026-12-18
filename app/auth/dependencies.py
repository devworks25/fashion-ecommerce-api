"""FastAPI dependencies that protect routes with Okta access tokens and scopes.

- ``get_token_customer``: any valid token (used by /auth/me).
- ``get_current_customer``: valid token with the customer scope (cart, profile, orders).
- ``require_admin``: valid token with the admin scope and the admin group.
"""

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.auth.schemas import CurrentCustomer
from app.auth.service import authenticate_token, ensure_admin_access, ensure_customer_access
from app.core.exceptions import AuthenticationError

bearer_scheme = HTTPBearer(auto_error=False, description="Okta access token")


def get_token_customer(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> CurrentCustomer:
    """Read the Bearer token, verify it and return who it belongs to.

    Args:
        credentials: Authorization header parsed by FastAPI.

    Returns:
        CurrentCustomer: The verified identity.

    Raises:
        AuthenticationError: If the token is missing or not valid.
    """
    if credentials is None or not credentials.credentials:
        raise AuthenticationError("Please log in. A Bearer access token is required.")
    return authenticate_token(credentials.credentials)


def get_current_customer(customer: CurrentCustomer = Depends(get_token_customer)) -> CurrentCustomer:
    """Allow the request only when the token has the customer scope.

    Args:
        customer: The verified identity.

    Returns:
        CurrentCustomer: The same customer.
    """
    return ensure_customer_access(customer)


def require_admin(customer: CurrentCustomer = Depends(get_token_customer)) -> CurrentCustomer:
    """Allow the request only with the admin scope and the Okta admin group.

    Args:
        customer: The verified identity.

    Returns:
        CurrentCustomer: The same customer when they are an admin.
    """
    return ensure_admin_access(customer)
