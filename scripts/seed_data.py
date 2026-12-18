"""Seed sample fashion categories, products (with stock) and customers.

Run with:  python -m scripts.seed_data
Run scripts.create_tables first. Default store rules are saved if none exist.
Categories that already exist (same slug)
are skipped together with their products, so the script is safe to re-run.
"""

import logging

from app.auth.schemas import CurrentCustomer
from app.category import repository as category_repository
from app.category import service as category_service
from app.category.schemas import CategoryCreate
from app.core.exceptions import ConflictError
from app.customer import service as customer_service
from app.customer.schemas import AddressCreate, CustomerCreate
from app.product import service as product_service
from app.product.schemas import ProductCreate, VariantCreate
from app.store_config import service as store_config_service

logger = logging.getLogger(__name__)

IMAGE_BASE_URL = "https://images.example.com/fashion"

SAMPLE_CATEGORIES = [
    {"name": "Men", "slug": "men", "description": "Shirts, trousers, jackets and more for men.", "sort_order": 1},
    {"name": "Women", "slug": "women", "description": "Dresses, tops, kurtas and denim for women.", "sort_order": 2},
    {"name": "Kids", "slug": "kids", "description": "Comfortable everyday wear for kids.", "sort_order": 3},
    {"name": "Footwear", "slug": "footwear", "description": "Sneakers, loafers and sandals.", "sort_order": 4},
    {"name": "Accessories", "slug": "accessories", "description": "Bags, belts, caps and scarves.", "sort_order": 5},
]

SAMPLE_PRODUCTS = {
    "men": [
        {
            "name": "Slim Fit Oxford Shirt",
            "brand": "Urban Thread",
            "price": 1499.0,
            "compare_at_price": 1999.0,
            "material": "100% Cotton",
            "tags": ["shirt", "formal", "office"],
            "sizes": ["S", "M", "L", "XL"],
            "colors": ["White", "Sky Blue"],
            "stock": 25,
        },
        {
            "name": "Stretch Chino Trousers",
            "brand": "Urban Thread",
            "price": 1799.0,
            "material": "98% Cotton, 2% Elastane",
            "tags": ["trousers", "chinos", "casual"],
            "sizes": ["30", "32", "34", "36"],
            "colors": ["Khaki", "Navy"],
            "stock": 18,
        },
        {
            "name": "Classic Denim Jacket",
            "brand": "Indigo Co",
            "price": 3299.0,
            "compare_at_price": 3999.0,
            "material": "Denim",
            "tags": ["jacket", "denim", "winter"],
            "sizes": ["M", "L", "XL"],
            "colors": ["Mid Blue"],
            "stock": 10,
        },
    ],
    "women": [
        {
            "name": "Floral Wrap Midi Dress",
            "brand": "Bloom",
            "price": 2499.0,
            "compare_at_price": 2999.0,
            "material": "Viscose",
            "tags": ["dress", "floral", "summer"],
            "sizes": ["XS", "S", "M", "L"],
            "colors": ["Rose Pink", "Black"],
            "stock": 15,
        },
        {
            "name": "Cotton Straight Kurta",
            "brand": "Desi Loom",
            "price": 1299.0,
            "material": "Cotton",
            "tags": ["kurta", "ethnic", "festive"],
            "sizes": ["S", "M", "L", "XL"],
            "colors": ["Mustard", "Teal"],
            "stock": 30,
        },
        {
            "name": "High Rise Skinny Jeans",
            "brand": "Indigo Co",
            "price": 1999.0,
            "material": "Stretch Denim",
            "tags": ["jeans", "denim", "casual"],
            "sizes": ["26", "28", "30", "32"],
            "colors": ["Dark Blue", "Black"],
            "stock": 20,
        },
    ],
    "kids": [
        {
            "name": "Graphic Print T-Shirt",
            "brand": "Little Steps",
            "price": 499.0,
            "material": "Cotton Jersey",
            "tags": ["t-shirt", "kids", "printed"],
            "sizes": ["4-5Y", "6-7Y", "8-9Y"],
            "colors": ["Yellow", "Red"],
            "stock": 40,
        },
    ],
    "footwear": [
        {
            "name": "Everyday White Sneakers",
            "brand": "Stride",
            "price": 2799.0,
            "compare_at_price": 3499.0,
            "material": "Synthetic Leather",
            "tags": ["sneakers", "shoes", "casual"],
            "sizes": ["7", "8", "9", "10"],
            "colors": ["White"],
            "stock": 12,
        },
        {
            "name": "Suede Penny Loafers",
            "brand": "Stride",
            "price": 3499.0,
            "material": "Suede",
            "tags": ["loafers", "shoes", "formal"],
            "sizes": ["8", "9", "10"],
            "colors": ["Tan", "Brown"],
            "stock": 8,
        },
    ],
    "accessories": [
        {
            "name": "Leather Tote Bag",
            "brand": "Carry All",
            "price": 3999.0,
            "material": "Genuine Leather",
            "tags": ["bag", "tote", "leather"],
            "sizes": ["One Size"],
            "colors": ["Black", "Cognac"],
            "stock": 9,
        },
        {
            "name": "Reversible Leather Belt",
            "brand": "Carry All",
            "price": 999.0,
            "material": "Leather",
            "tags": ["belt", "leather"],
            "sizes": ["32", "34", "36"],
            "colors": ["Black/Brown"],
            "stock": 22,
        },
        {
            "name": "Printed Silk Scarf",
            "brand": "Bloom",
            "price": 1199.0,
            "material": "Silk",
            "tags": ["scarf", "silk", "gift"],
            "sizes": ["One Size"],
            "colors": ["Emerald", "Ivory"],
            "stock": 14,
        },
    ],
}

SAMPLE_CUSTOMERS = [
    {
        "customer_id": "seed-customer-001",
        "email": "aarav.sharma@example.com",
        "first_name": "Aarav",
        "last_name": "Sharma",
        "phone": "+91 98765 43210",
        "preferred_size": "M",
        "address": {
            "label": "Home",
            "full_name": "Aarav Sharma",
            "phone": "+91 98765 43210",
            "line1": "Flat 402, Lotus Residency",
            "line2": "Baner Road",
            "city": "Pune",
            "state": "Maharashtra",
            "postal_code": "411045",
            "country": "IN",
        },
    },
    {
        "customer_id": "seed-customer-002",
        "email": "meera.iyer@example.com",
        "first_name": "Meera",
        "last_name": "Iyer",
        "phone": "+91 91234 56789",
        "preferred_size": "S",
        "address": {
            "label": "Work",
            "full_name": "Meera Iyer",
            "phone": "+91 91234 56789",
            "line1": "5th Floor, Tech Park",
            "line2": "Outer Ring Road",
            "city": "Bengaluru",
            "state": "Karnataka",
            "postal_code": "560103",
            "country": "IN",
        },
    },
]


def build_image_url(product_name: str, position: int) -> str:
    """Build a sample image URL for a product.

    Args:
        product_name: The product name.
        position: Image number.

    Returns:
        str: The image URL.
    """
    file_name = product_service.make_sku_part(product_name).lower()
    return f"{IMAGE_BASE_URL}/{file_name}-{position}.jpg"


def build_product_payload(category_id: str, sample: dict) -> ProductCreate:
    """Turn a sample product dict into a ProductCreate model.

    Args:
        category_id: The category the product belongs to.
        sample: One entry from SAMPLE_PRODUCTS.

    Returns:
        ProductCreate: The product ready to create.
    """
    variants = []
    for color in sample["colors"]:
        for size in sample["sizes"]:
            variants.append(VariantCreate(size=size, color=color, initial_stock=sample["stock"]))

    return ProductCreate(
        name=sample["name"],
        description=f"{sample['name']} by {sample['brand']}, made from {sample['material'].lower()}.",
        category_id=category_id,
        brand=sample["brand"],
        price=sample["price"],
        compare_at_price=sample.get("compare_at_price"),
        material=sample["material"],
        tags=sample["tags"],
        image_urls=[build_image_url(sample["name"], 1), build_image_url(sample["name"], 2)],
        variants=variants,
    )


def seed_catalog() -> tuple[int, int]:
    """Create sample categories and their products.

    Returns:
        tuple[int, int]: Number of categories and products created.
    """
    categories_created = 0
    products_created = 0
    for category_data in SAMPLE_CATEGORIES:
        if category_repository.find_category_by_slug(category_data["slug"]):
            logger.info("Category '%s' already exists, skipping.", category_data["slug"])
            continue

        category = category_service.create_category(CategoryCreate(**category_data))
        categories_created += 1
        for sample in SAMPLE_PRODUCTS.get(category.slug, []):
            product = product_service.create_product(build_product_payload(category.category_id, sample))
            products_created += 1
            logger.info("  + %s (%s variants)", product.name, len(product.variants))
    return categories_created, products_created


def seed_customers() -> int:
    """Create sample customer profiles with one address each.

    These ids are not real Okta users. They are only for browsing data.

    Returns:
        int: Number of customers created.
    """
    created = 0
    for sample in SAMPLE_CUSTOMERS:
        identity = CurrentCustomer(
            customer_id=sample["customer_id"],
            subject=sample["email"],
            email=sample["email"],
        )
        profile = CustomerCreate(
            first_name=sample["first_name"],
            last_name=sample["last_name"],
            phone=sample["phone"],
            preferred_size=sample["preferred_size"],
        )
        try:
            customer_service.register_customer(identity, profile)
        except ConflictError:
            logger.info("Customer %s already exists, skipping.", sample["email"])
            continue
        customer_service.add_address(sample["customer_id"], AddressCreate(**sample["address"], is_default=True))
        created += 1
    return created


def main() -> None:
    """Entry point for the command line."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if store_config_service.save_default_rules_if_missing():
        logger.info("Saved default store rules.")
    categories, products = seed_catalog()
    customers = seed_customers()
    logger.info("Seeded %s categories, %s products and %s customers.", categories, products, customers)


if __name__ == "__main__":
    main()
