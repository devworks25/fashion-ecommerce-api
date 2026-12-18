"""Business rules for fashion categories."""

import re

from app.category import repository
from app.category.schemas import CategoryCreate, CategoryListResponse, CategoryResponse, CategoryUpdate
from app.core.database import decode_page_token, encode_page_token, generate_id, utc_now_iso
from app.core.exceptions import BadRequestError, ConflictError, NotFoundError
from app.product import repository as product_repository


def make_slug(text: str) -> str:
    """Turn a name into a URL friendly slug.

    Args:
        text: Any text, for example "Women's Ethnic Wear".

    Returns:
        str: For example "womens-ethnic-wear".
    """
    text = text.lower().replace("'", "")
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-")


def ensure_slug_is_free(slug: str, current_category_id: str | None = None) -> None:
    """Make sure no other category uses this slug.

    Args:
        slug: The slug to check.
        current_category_id: The category being updated, allowed to keep its slug.

    Raises:
        ConflictError: If another category already uses the slug.
    """
    existing = repository.find_category_by_slug(slug)
    if existing and existing["category_id"] != current_category_id:
        raise ConflictError(f"The slug '{slug}' is already used by another category.")


def ensure_parent_exists(parent_id: str | None) -> None:
    """Make sure a parent category exists when one is given.

    Args:
        parent_id: The parent category id, or None.

    Raises:
        BadRequestError: If the parent category does not exist.
    """
    if parent_id and repository.find_category_by_id(parent_id) is None:
        raise BadRequestError(f"Parent category {parent_id} does not exist.")


def create_category(data: CategoryCreate) -> CategoryResponse:
    """Create a new category.

    Args:
        data: The category details.

    Returns:
        CategoryResponse: The created category.
    """
    slug = data.slug or make_slug(data.name)
    if not slug:
        raise BadRequestError("Could not build a slug from the category name.")
    ensure_slug_is_free(slug)
    ensure_parent_exists(data.parent_id)

    now = utc_now_iso()
    item = data.model_dump()
    item.update({"category_id": generate_id(), "slug": slug, "created_at": now, "updated_at": now})
    repository.insert_category(item)
    return CategoryResponse(**item)


def get_category(category_id: str) -> CategoryResponse:
    """Read one category by id.

    Args:
        category_id: The category id.

    Returns:
        CategoryResponse: The category.

    Raises:
        NotFoundError: If the category does not exist.
    """
    item = repository.find_category_by_id(category_id)
    if item is None:
        raise NotFoundError(f"Category {category_id} was not found.")
    return CategoryResponse(**item)


def get_category_by_slug(slug: str) -> CategoryResponse:
    """Read one category by slug.

    Args:
        slug: The category slug.

    Returns:
        CategoryResponse: The category.

    Raises:
        NotFoundError: If no category has this slug.
    """
    item = repository.find_category_by_slug(slug)
    if item is None:
        raise NotFoundError(f"Category with slug '{slug}' was not found.")
    return CategoryResponse(**item)


def list_categories(limit: int = 50, next_token: str | None = None) -> CategoryListResponse:
    """List categories sorted by sort order and name.

    Args:
        limit: Max number of categories per page.
        next_token: Token from the previous page.

    Returns:
        CategoryListResponse: The categories and the next page token.
    """
    items, last_key = repository.scan_categories(limit, decode_page_token(next_token))
    categories = []
    for item in items:
        categories.append(CategoryResponse(**item))
    categories.sort(key=get_category_sort_key)
    return CategoryListResponse(items=categories, next_token=encode_page_token(last_key))


def get_category_sort_key(category: CategoryResponse) -> tuple:
    """Sort helper: by sort order first, then by name.

    Args:
        category: A category.

    Returns:
        tuple: The sort key.
    """
    return (category.sort_order, category.name.lower())


def update_category(category_id: str, data: CategoryUpdate) -> CategoryResponse:
    """Update a category with the fields that were sent.

    Args:
        category_id: The category id.
        data: The fields to change.

    Returns:
        CategoryResponse: The updated category.
    """
    fields = data.model_dump(exclude_unset=True)
    if not fields:
        return get_category(category_id)

    if "slug" in fields:
        ensure_slug_is_free(fields["slug"], category_id)
    if fields.get("parent_id"):
        if fields["parent_id"] == category_id:
            raise BadRequestError("A category cannot be its own parent.")
        ensure_parent_exists(fields["parent_id"])

    fields["updated_at"] = utc_now_iso()
    item = repository.update_category_fields(category_id, fields)
    return CategoryResponse(**item)


def delete_category(category_id: str) -> None:
    """Delete a category that has no products.

    Args:
        category_id: The category id.

    Raises:
        ConflictError: If products still use this category.
    """
    get_category(category_id)
    if product_repository.category_has_products(category_id):
        raise ConflictError("This category still has products. Move or delete them first.")
    repository.remove_category(category_id)
