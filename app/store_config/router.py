"""Store rules endpoints mounted at /api/v1/store-config."""

from fastapi import APIRouter, Depends

from app.auth.dependencies import require_admin
from app.auth.schemas import CurrentCustomer
from app.store_config import service
from app.store_config.schemas import StoreRulesResponse, StoreRulesUpdate

router = APIRouter()


@router.get("", response_model=StoreRulesResponse, summary="Get store rules")
def get_store_rules():
    """Return currency, shipping fees, delivery days and cart limit.

    Public, so storefronts can show the free shipping threshold and delivery times.

    Returns:
        StoreRulesResponse: The current rules.
    """
    return service.get_store_rules()


@router.patch("", response_model=StoreRulesResponse, summary="Update store rules (admin)")
def update_store_rules(data: StoreRulesUpdate, admin: CurrentCustomer = Depends(require_admin)):
    """Change some store rules. Admin only. Takes effect for new carts, quotes and orders.

    Args:
        data: The rules to change. Send ``expected_version`` to avoid overwriting another change.
        admin: The logged in admin.

    Returns:
        StoreRulesResponse: The rules after the change.
    """
    return service.update_store_rules(data, admin.customer_id)
