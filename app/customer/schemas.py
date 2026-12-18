"""Pydantic models for customer profiles and shipping addresses."""

from pydantic import BaseModel, EmailStr, Field


class AddressBase(BaseModel):
    """A shipping address."""

    label: str = Field(default="Home", max_length=30, examples=["Home"])
    full_name: str = Field(min_length=2, max_length=100)
    phone: str = Field(pattern=r"^\+?[0-9 -]{7,20}$", examples=["+91 98765 43210"])
    line1: str = Field(min_length=3, max_length=200)
    line2: str | None = Field(default=None, max_length=200)
    city: str = Field(min_length=2, max_length=100)
    state: str = Field(min_length=2, max_length=100)
    postal_code: str = Field(min_length=3, max_length=12, examples=["411057"])
    country: str = Field(default="IN", min_length=2, max_length=2, description="ISO country code.")


class AddressCreate(AddressBase):
    """Data needed to add an address."""

    is_default: bool = False


class AddressUpdate(BaseModel):
    """Fields that can be changed on an address. Only sent fields are updated."""

    label: str | None = Field(default=None, max_length=30)
    full_name: str | None = Field(default=None, min_length=2, max_length=100)
    phone: str | None = Field(default=None, pattern=r"^\+?[0-9 -]{7,20}$")
    line1: str | None = Field(default=None, min_length=3, max_length=200)
    line2: str | None = Field(default=None, max_length=200)
    city: str | None = Field(default=None, min_length=2, max_length=100)
    state: str | None = Field(default=None, min_length=2, max_length=100)
    postal_code: str | None = Field(default=None, min_length=3, max_length=12)
    country: str | None = Field(default=None, min_length=2, max_length=2)
    is_default: bool | None = None


class AddressResponse(AddressBase):
    """A saved address."""

    address_id: str
    is_default: bool = False


class CustomerCreate(BaseModel):
    """Data needed to create the profile of the logged in customer."""

    first_name: str = Field(min_length=1, max_length=60)
    last_name: str = Field(min_length=1, max_length=60)
    email: EmailStr | None = Field(default=None, description="Taken from the Okta token when left empty.")
    phone: str | None = Field(default=None, pattern=r"^\+?[0-9 -]{7,20}$")
    preferred_size: str | None = Field(default=None, max_length=20)


class CustomerUpdate(BaseModel):
    """Fields that can be changed on a profile. Only sent fields are updated."""

    first_name: str | None = Field(default=None, min_length=1, max_length=60)
    last_name: str | None = Field(default=None, min_length=1, max_length=60)
    phone: str | None = Field(default=None, pattern=r"^\+?[0-9 -]{7,20}$")
    preferred_size: str | None = Field(default=None, max_length=20)


class CustomerResponse(BaseModel):
    """A customer profile."""

    customer_id: str
    email: str
    first_name: str
    last_name: str
    phone: str | None = None
    preferred_size: str | None = None
    addresses: list[AddressResponse] = Field(default_factory=list)
    created_at: str
    updated_at: str
