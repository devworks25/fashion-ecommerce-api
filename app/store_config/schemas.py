"""Pydantic models for store rules kept in the store_config table."""

from pydantic import BaseModel, Field, model_validator

MAX_CART_LINES_LIMIT = 49


class StoreRules(BaseModel):
    """Business rules of the store. Admins change them through the API."""

    currency: str = Field(default="INR", pattern=r"^[A-Z]{3}$", description="ISO currency code.")
    shipping_fee: float = Field(default=99.0, ge=0, description="Standard delivery fee.")
    express_shipping_fee: float = Field(default=199.0, ge=0, description="Express delivery fee.")
    free_shipping_threshold: float = Field(default=1999.0, ge=0, description="Standard delivery is free from here.")
    standard_delivery_days: int = Field(default=5, ge=1, le=30, description="Working days for standard delivery.")
    express_delivery_days: int = Field(default=2, ge=1, le=30, description="Working days for express delivery.")
    default_carrier: str = Field(default="Store Logistics", min_length=2, max_length=60)
    max_cart_lines: int = Field(
        default=40,
        ge=1,
        le=MAX_CART_LINES_LIMIT,
        description="Different items allowed in a cart. Max 49 so checkout fits in one DynamoDB transaction.",
    )

    @model_validator(mode="after")
    def check_express_is_faster(self):
        """Make sure express delivery is not slower than standard delivery.

        Returns:
            StoreRules: The validated rules.

        Raises:
            ValueError: If express takes more days than standard.
        """
        if self.express_delivery_days > self.standard_delivery_days:
            raise ValueError("express_delivery_days cannot be more than standard_delivery_days.")
        return self


class StoreRulesUpdate(BaseModel):
    """Rules to change. Only sent fields are updated."""

    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    shipping_fee: float | None = Field(default=None, ge=0)
    express_shipping_fee: float | None = Field(default=None, ge=0)
    free_shipping_threshold: float | None = Field(default=None, ge=0)
    standard_delivery_days: int | None = Field(default=None, ge=1, le=30)
    express_delivery_days: int | None = Field(default=None, ge=1, le=30)
    default_carrier: str | None = Field(default=None, min_length=2, max_length=60)
    max_cart_lines: int | None = Field(default=None, ge=1, le=MAX_CART_LINES_LIMIT)
    expected_version: int | None = Field(
        default=None,
        ge=0,
        description="Send the version you last read to avoid overwriting someone else's change.",
    )


class StoreRulesResponse(StoreRules):
    """Store rules with change tracking."""

    version: int = Field(description="Goes up by one on every change. 0 means built-in defaults.")
    updated_at: str | None = None
    updated_by: str | None = None
