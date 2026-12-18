"""Pydantic models for login, token exchange and the logged in customer."""

from pydantic import BaseModel, Field


class LoginResponse(BaseModel):
    """Data the client needs to send the user to the Okta login page."""

    authorization_url: str = Field(description="Open this URL in the browser to log in with Okta.")
    state: str = Field(description="Random value that must come back unchanged on the callback.")
    code_challenge_method: str = "S256"


class TokenExchangeRequest(BaseModel):
    """Request body for native apps that run PKCE themselves."""

    code: str = Field(description="Authorization code returned by Okta.")
    code_verifier: str = Field(min_length=43, max_length=128, description="The original PKCE code verifier.")
    redirect_uri: str | None = Field(default=None, description="Redirect URI used when starting the login.")


class RefreshTokenRequest(BaseModel):
    """Request body to get new tokens with a refresh token."""

    refresh_token: str


class TokenResponse(BaseModel):
    """Tokens returned by Okta after a successful login or refresh."""

    access_token: str
    token_type: str = "Bearer"
    expires_in: int
    scope: str | None = None
    id_token: str | None = None
    refresh_token: str | None = None


class CurrentCustomer(BaseModel):
    """The logged in user, built from a verified Okta access token."""

    customer_id: str = Field(description="Okta user id (uid claim, falls back to sub).")
    subject: str = Field(description="The token sub claim.")
    email: str | None = None
    groups: list[str] = Field(default_factory=list)
    scopes: list[str] = Field(default_factory=list)
    is_admin: bool = False
