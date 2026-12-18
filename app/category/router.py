"""Category endpoints mounted at /api/v1/categories."""

from fastapi import APIRouter, Depends, Query, status

from app.auth.dependencies import require_admin
from app.category import service
from app.category.schemas import CategoryCreate, CategoryListResponse, CategoryResponse, CategoryUpdate

router = APIRouter()


@router.get("", response_model=CategoryListResponse, summary="List categories")
def list_categories(
    limit: int = Query(50, ge=1, le=100),
    next_token: str | None = Query(None, description="Token from the previous page."),
):
    """Return a page of categories.

    Args:
        limit: Max number of categories.
        next_token: Token for the next page.

    Returns:
        CategoryListResponse: Categories and the next page token.
    """
    return service.list_categories(limit, next_token)


@router.get("/slug/{slug}", response_model=CategoryResponse, summary="Get category by slug")
def get_category_by_slug(slug: str):
    """Return the category with this slug.

    Args:
        slug: The category slug, for example "women".

    Returns:
        CategoryResponse: The category.
    """
    return service.get_category_by_slug(slug)


@router.get("/{category_id}", response_model=CategoryResponse, summary="Get category")
def get_category(category_id: str):
    """Return one category by id.

    Args:
        category_id: The category id.

    Returns:
        CategoryResponse: The category.
    """
    return service.get_category(category_id)


@router.post(
    "",
    response_model=CategoryResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create category (admin)",
    dependencies=[Depends(require_admin)],
)
def create_category(data: CategoryCreate):
    """Create a new category. Admin only.

    Args:
        data: The category details.

    Returns:
        CategoryResponse: The created category.
    """
    return service.create_category(data)


@router.patch(
    "/{category_id}",
    response_model=CategoryResponse,
    summary="Update category (admin)",
    dependencies=[Depends(require_admin)],
)
def update_category(category_id: str, data: CategoryUpdate):
    """Update a category. Admin only.

    Args:
        category_id: The category id.
        data: The fields to change.

    Returns:
        CategoryResponse: The updated category.
    """
    return service.update_category(category_id, data)


@router.delete(
    "/{category_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete category (admin)",
    dependencies=[Depends(require_admin)],
)
def delete_category(category_id: str):
    """Delete a category that has no products. Admin only.

    Args:
        category_id: The category id.
    """
    service.delete_category(category_id)
