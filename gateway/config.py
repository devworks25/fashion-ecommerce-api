"""Gateway settings loaded from environment variables or a .env file.

Okta values are not repeated here. The gateway reads them from
``app.core.config`` so the gateway and the app always share one auth setup.
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class GatewaySettings(BaseSettings):
    """Values used only by the gateway, set with ``GATEWAY_`` environment variables."""

    model_config = SettingsConfigDict(env_prefix="GATEWAY_", env_file=".env", env_file_encoding="utf-8", extra="ignore")

    backend_url: str = "http://127.0.0.1:8002"
    public_url: str = "http://localhost:8000"
    # Scopes asked for when an MCP client logs in. Empty means OKTA_SCOPES.
    login_scopes: str = ""
    # "login" makes Okta show its sign-in page every time. Empty reuses the browser's Okta session.
    login_prompt: str = "login"

    # False lets anyone browse the catalog over MCP. Desktop clients then never start the login.
    mcp_require_login: bool = True
    rate_limit_requests: int = 120
    rate_limit_seconds: int = 60

@lru_cache
def get_gateway_settings() -> GatewaySettings:
    """Build the gateway settings once and reuse them.

    Returns:
        GatewaySettings: The cached settings.
    """
    return GatewaySettings()
