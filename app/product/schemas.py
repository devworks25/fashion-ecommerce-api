"""Pydantic models for fashion products and their size/color variants."""

from enum import Enum

from pydantic import BaseModel, Field, model_validator


class VariantCreate(BaseModel):
    """One size and color combination of a product, with its starting stock."""

    size: str = Field(min_length=1, max_length=20, examples=["M"])
    color: str = Field(min_length=1, max_length=40, examples=["Navy Blue"])
    sku: str | None = Field(
        default=None,
        pattern=r"^[A-Za-z0-9-]{3,64}$",
        description="Stock keeping unit. Made automatically when left empty.",
    )
    initial_stock: int = Field(default=0, ge=0, description="Units in stock when the variant is created.")


class Variant(BaseModel):
    """A saved product variant."""

    sku: str
    size: str
    color: str


class ProductCreate(BaseModel):
    """Data needed to create a product."""

    name: str = Field(min_length=2, max_length=150, examples=["Slim Fit Oxford Shirt"])
    description: str | None = Field(default=None, max_length=3000)
    category_id: str
    brand: str | None = Field(default=None, max_length=80)
    price: float = Field(gt=0, description="Selling price in the store currency.")
    compare_at_price: float | None = Field(default=None, gt=0, description="Original price shown as struck out.")
    material: str | None = Field(default=None, max_length=120)
    tags: list[str] = Field(default_factory=list)
    image_urls: list[str] = Field(default_factory=list)
    is_active: bool = True
    variants: list[VariantCreate] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def check_variants_are_unique(self):
        """Make sure no size and color pair or sku is listed twice.

        Returns:
            ProductCreate: The validated model.

        Raises:
            ValueError: If a variant is repeated.
        """
        seen_pairs = set()
        seen_skus = set()
        for variant in self.variants:
            pair = (variant.size.lower(), variant.color.lower())
            if pair in seen_pairs:
                raise ValueError(f"Variant {variant.size}/{variant.color} is listed twice.")
            seen_pairs.add(pair)
            if variant.sku:
                if variant.sku.upper() in seen_skus:
                    raise ValueError(f"SKU {variant.sku} is listed twice.")
                seen_skus.add(variant.sku.upper())
        return self


class ProductUpdate(BaseModel):
    """Fields that can be changed on a product. Only sent fields are updated."""

    name: str | None = Field(default=None, min_length=2, max_length=150)
    description: str | None = Field(default=None, max_length=3000)
    category_id: str | None = None
    brand: str | None = Field(default=None, max_length=80)
    price: float | None = Field(default=None, gt=0)
    compare_at_price: float | None = Field(default=None, gt=0)
    material: str | None = Field(default=None, max_length=120)
    tags: list[str] | None = None
    image_urls: list[str] | None = None
    is_active: bool | None = None


class ProductResponse(BaseModel):
    """A product as returned by the API."""

    product_id: str
    name: str
    description: str | None = None
    category_id: str
    brand: str | None = None
    price: float
    compare_at_price: float | None = None
    currency: str
    material: str | None = None
    tags: list[str] = Field(default_factory=list)
    image_urls: list[str] = Field(default_factory=list)
    is_active: bool
    sizes: list[str]
    colors: list[str]
    variants: list[Variant]
    created_at: str
    updated_at: str


class ProductListResponse(BaseModel):
    """A page of products."""

    items: list[ProductResponse]
    next_token: str | None = None


class ProductSortField(str, Enum):
    """Fields that product lists can be sorted by."""

    price = "price"
    created_at = "created_at"


class SortDirection(str, Enum):
    """Sort direction."""

    asc = "asc"
    desc = "desc"


class ProductFilters(BaseModel):
    """Filters for listing and searching products."""

    category_id: str | None = None
    size: str | None = None
    color: str | None = None
    brand: str | None = None
    min_price: float | None = Field(default=None, ge=0)
    max_price: float | None = Field(default=None, ge=0)
    search: str | None = Field(default=None, max_length=100)
    sort_by: ProductSortField = ProductSortField.price
    sort_direction: SortDirection = SortDirection.asc
    include_inactive: bool = False
    limit: int = Field(default=20, ge=1, le=100)
    next_token: str | None = None
