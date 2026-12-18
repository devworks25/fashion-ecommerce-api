"""Shared test fixtures: mocked DynamoDB (moto), test Okta keys and API clients."""

import os
import time

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from jose import jwk, jwt
from moto import mock_aws

os.environ["AWS_ACCESS_KEY_ID"] = "testing"
os.environ["AWS_SECRET_ACCESS_KEY"] = "testing"
os.environ["AWS_REGION"] = "ap-south-1"
os.environ["AWS_DEFAULT_REGION"] = "ap-south-1"
os.environ["DYNAMODB_ENDPOINT_URL"] = ""
os.environ["TABLE_PREFIX"] = "test-fashion"
os.environ["OKTA_ISSUER"] = "https://test.okta.com/oauth2/default"
os.environ["OKTA_CLIENT_ID"] = "test-client-id"
os.environ["OKTA_AUDIENCE"] = "api://default"
os.environ["OKTA_ADMIN_GROUP"] = "FashionStoreAdmins"
os.environ["OKTA_CUSTOMER_SCOPE"] = "fashion.customer"
os.environ["OKTA_ADMIN_SCOPE"] = "fashion.admin"
os.environ["OKTA_CLIENT_SECRET"] = ""
os.environ["OKTA_REDIRECT_URI"] = "http://localhost:8000/api/v1/auth/callback"
os.environ["OKTA_SCOPES"] = "openid profile email offline_access fashion.customer"
os.environ["GATEWAY_PUBLIC_URL"] = "http://localhost:8000"
os.environ["GATEWAY_LOGIN_SCOPES"] = ""
os.environ["GATEWAY_LOGIN_PROMPT"] = "login"
os.environ["GATEWAY_MCP_REQUIRE_LOGIN"] = "true"
os.environ["GATEWAY_RATE_LIMIT_REQUESTS"] = "120"
os.environ["MCP_ACCESS_TOKEN"] = ""

from app.auth.dependencies import get_token_customer  # noqa: E402
from app.auth.schemas import CurrentCustomer  # noqa: E402
from app.auth.service import jwks_cache  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.database import reset_connections  # noqa: E402
from app.main import app  # noqa: E402
from app.store_config.service import rules_cache  # noqa: E402
from scripts.create_tables import create_tables  # noqa: E402

TEST_KEY_ID = "test-key-1"
CUSTOMER_SCOPES = ["openid", "profile", "email", "fashion.customer"]
CUSTOMER = CurrentCustomer(
    customer_id="okta-user-1",
    subject="riya@example.com",
    email="riya@example.com",
    scopes=CUSTOMER_SCOPES,
)
OTHER_CUSTOMER = CurrentCustomer(
    customer_id="okta-user-2",
    subject="kabir@example.com",
    email="kabir@example.com",
    scopes=CUSTOMER_SCOPES,
)
ADMIN = CurrentCustomer(
    customer_id="okta-admin-1",
    subject="admin@example.com",
    email="admin@example.com",
    groups=["FashionStoreAdmins"],
    scopes=CUSTOMER_SCOPES + ["fashion.admin"],
    is_admin=True,
)


@pytest.fixture(autouse=True)
def dynamodb_tables():
    """Start a fresh mocked DynamoDB with all tables for every test.

    Yields:
        None
    """
    get_settings.cache_clear()
    rules_cache.clear()
    with mock_aws():
        reset_connections()
        create_tables()
        yield
    reset_connections()
    app.dependency_overrides.clear()


@pytest.fixture
def client() -> TestClient:
    """Return a test client without any logged in user.

    Returns:
        TestClient: The API client.
    """
    return TestClient(app)


def make_client_for(customer: CurrentCustomer) -> TestClient:
    """Return a test client that acts as the given customer.

    Only token checking is skipped; scope and admin checks still run.

    Args:
        customer: The customer to log in as.

    Returns:
        TestClient: The API client.
    """

    def override_token_customer() -> CurrentCustomer:
        """Return the fixed test customer instead of checking a token."""
        return customer

    app.dependency_overrides[get_token_customer] = override_token_customer
    return TestClient(app)


@pytest.fixture
def customer_client() -> TestClient:
    """Return a client logged in as a normal customer.

    Returns:
        TestClient: The API client.
    """
    return make_client_for(CUSTOMER)


@pytest.fixture
def admin_client() -> TestClient:
    """Return a client logged in as a store admin.

    Returns:
        TestClient: The API client.
    """
    return make_client_for(ADMIN)


@pytest.fixture(scope="session")
def rsa_private_key() -> bytes:
    """Create one RSA private key for signing test tokens.

    Returns:
        bytes: PEM encoded private key.
    """
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )


@pytest.fixture
def okta_keys(rsa_private_key: bytes) -> bytes:
    """Load the test public key into the JWKS cache, as if fetched from Okta.

    Args:
        rsa_private_key: The test private key.

    Yields:
        bytes: The private key, for signing tokens.
    """
    private_key = serialization.load_pem_private_key(rsa_private_key, password=None)
    public_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    public_jwk = jwk.construct(public_pem, "RS256").to_dict()
    public_jwk["kid"] = TEST_KEY_ID
    jwks_cache.keys = {TEST_KEY_ID: public_jwk}
    jwks_cache.fetched_at = time.time()
    yield rsa_private_key
    jwks_cache.clear()


def make_token(private_key: bytes, **claim_overrides) -> str:
    """Create a signed Okta-like access token for tests.

    Args:
        private_key: PEM private key used to sign.
        **claim_overrides: Claims to add or replace.

    Returns:
        str: The signed JWT.
    """
    now = int(time.time())
    claims = {
        "iss": "https://test.okta.com/oauth2/default",
        "aud": "api://default",
        "sub": "riya@example.com",
        "uid": "okta-user-1",
        "cid": "test-client-id",
        "scp": ["openid", "profile", "email", "fashion.customer"],
        "iat": now,
        "exp": now + 3600,
    }
    claims.update(claim_overrides)
    return jwt.encode(claims, private_key, algorithm="RS256", headers={"kid": TEST_KEY_ID})


def create_sample_product(admin_client: TestClient, stock: int = 5, price: float = 1499.0) -> dict:
    """Create a category and a product with two variants through the API.

    Args:
        admin_client: Client logged in as admin.
        stock: Starting stock for every variant.
        price: Product price.

    Returns:
        dict: The created product.
    """
    category = admin_client.post("/api/v1/categories", json={"name": "Men"})
    if category.status_code == 409:
        category_id = admin_client.get("/api/v1/categories/slug/men").json()["category_id"]
    else:
        category_id = category.json()["category_id"]

    response = admin_client.post(
        "/api/v1/products",
        json={
            "name": f"Oxford Shirt {price}",
            "category_id": category_id,
            "brand": "Urban Thread",
            "price": price,
            "tags": ["shirt"],
            "variants": [
                {"size": "M", "color": "White", "initial_stock": stock},
                {"size": "L", "color": "White", "initial_stock": stock},
            ],
        },
    )
    assert response.status_code == 201, response.text
    return response.json()
