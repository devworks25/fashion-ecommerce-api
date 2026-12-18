"""Pydantic models for fashion categories."""

from pydantic import BaseModel, Field


class CategoryCreate(BaseModel):
    """Data needed to create a category such as Men, Women or Accessories."""

    name: str = Field(min_length=2, max_length=80, examples=["Women"])
    slug: str | None = Field(
        default=None,
        pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$",
        description="URL friendly name. Made from the name when left empty.",
        examples=["women"],
    )
    description: str | None = Field(default=None, max_length=500)
    parent_id: str | None = Field(default=None, description="Parent category id for sub categories.")
    image_url: str | None = None
    sort_order: int = 0


class CategoryUpdate(BaseModel):
    """Fields that can be changed on a category. Only sent fields are updated."""

    name: str | None = Field(default=None, min_length=2, max_length=80)
    slug: str | None = Field(default=None, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    description: str | None = Field(default=None, max_length=500)
    parent_id: str | None = None
    image_url: str | None = None
    sort_order: int | None = None


class CategoryResponse(BaseModel):
    """A category as returned by the API."""

    category_id: str
    name: str
    slug: str
    description: str | None = None
    parent_id: str | None = None
    image_url: str | None = None
    sort_order: int = 0
    created_at: str
    updated_at: str


class CategoryListResponse(BaseModel):
    """A page of categories."""

    items: list[CategoryResponse]
    next_token: str | None = None
