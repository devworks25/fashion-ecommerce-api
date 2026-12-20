"""Application settings loaded from environment variables or a .env file."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All configurable values for the Fashion Store API.

    Every field can be overridden with an environment variable of the same
    name in upper case, for example ``AWS_REGION`` or ``OKTA_ISSUER``.
    """

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Fashion Store API"
    app_version: str = "1.0.0"
    environment: str = "local"
    cors_allowed_origins: str = "http://localhost:3000"

    aws_region: str = "ap-south-1"
    aws_access_key_id: str | None = None
    aws_secret_access_key: str | None = None
    dynamodb_endpoint_url: str | None = None

    table_prefix: str = "fashion"

    okta_issuer: str = "https://your-okta-domain.okta.com/oauth2/default"
    okta_client_id: str = "your-okta-client-id"
    okta_client_secret: str | None = None
    okta_redirect_uri: str = "http://localhost:8000/api/v1/auth/callback"
    okta_admin_redirect_uri: str = "http://localhost:8000/api/v1/admin/callback"
    okta_post_logout_redirect_uri: str | None = None
    okta_audience: str = "api://fashion-store"
    okta_scopes: str = "openid profile email offline_access fashion.customer"
    okta_customer_scope: str = "fashion.customer"
    okta_admin_scope: str = "fashion.admin"
    okta_admin_group: str = "FashionStoreAdmins"
    jwks_cache_seconds: int = 3600
    pkce_cookie_secure: bool = False
    mcp_access_token: str | None = None

    store_config_cache_seconds: int = 30

    @property
    def categories_table(self) -> str:
        """Return the full DynamoDB table name for categories."""
        return f"{self.table_prefix}-categories"

    @property
    def products_table(self) -> str:
        """Return the full DynamoDB table name for products."""
        return f"{self.table_prefix}-products"

    @property
    def customers_table(self) -> str:
        """Return the full DynamoDB table name for customers."""
        return f"{self.table_prefix}-customers"

    @property
    def cart_table(self) -> str:
        """Return the full DynamoDB table name for shopping carts."""
        return f"{self.table_prefix}-cart"

    @property
    def orders_table(self) -> str:
        """Return the full DynamoDB table name for orders."""
        return f"{self.table_prefix}-orders"

    @property
    def inventory_table(self) -> str:
        """Return the full DynamoDB table name for inventory."""
        return f"{self.table_prefix}-inventory"

    @property
    def store_config_table(self) -> str:
        """Return the full DynamoDB table name for store rules."""
        return f"{self.table_prefix}-store-config"

    @property
    def shipments_table(self) -> str:
        """Return the full DynamoDB table name for shipments."""
        return f"{self.table_prefix}-shipments"

    @property
    def okta_authorize_url(self) -> str:
        """Return the Okta authorization endpoint URL."""
        return f"{self.okta_issuer}/v1/authorize"

    @property
    def okta_token_url(self) -> str:
        """Return the Okta token endpoint URL."""
        return f"{self.okta_issuer}/v1/token"

    @property
    def okta_jwks_url(self) -> str:
        """Return the Okta JSON Web Key Set URL used to verify tokens."""
        return f"{self.okta_issuer}/v1/keys"

    @property
    def okta_logout_url(self) -> str:
        """Return the Okta logout endpoint URL."""
        return f"{self.okta_issuer}/v1/logout"

    @property
    def okta_revoke_url(self) -> str:
        """Return the Okta token revocation endpoint URL."""
        return f"{self.okta_issuer}/v1/revoke"

    @property
    def cors_origin_list(self) -> list[str]:
        """Return the allowed CORS origins as a list.

        Returns:
            list[str]: Origins split from the comma separated setting.
        """
        origins = []
        for origin in self.cors_allowed_origins.split(","):
            if origin.strip():
                origins.append(origin.strip())
        return origins


@lru_cache
def get_settings() -> Settings:
    """Build the settings object once and reuse it.

    Returns:
        Settings: The cached application settings.
    """
    return Settings()
