"""Pydantic models for login, token exchange and the logged in customer."""

from pydantic import BaseModel, Field

from app.customer.schemas import CustomerResponse


class LoginResponse(BaseModel):
    """Data the client needs to send the user to the Okta login page."""

    authorization_url: str = Field(description="Open this URL in the browser to log in with Okta.")
    state: str = Field(description="Random value that must come back unchanged on the callback.")
    code_challenge_method: str = "S256"
    code_verifier: str = Field(description="PKCE verifier. Needed to exchange the code with POST /auth/token.")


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


class PostLoginResponse(TokenResponse):
    """Tokens plus the store profile, returned right after login."""

    customer_id: str = Field(description="Okta user id the profile is stored under.")
    email: str | None = None
    scopes: list[str] = Field(default_factory=list)
    is_admin: bool = False
    profile_created: bool = Field(default=False, description="True when the profile was created by this login.")
    customer: CustomerResponse | None = Field(
        default=None,
        description="The store profile. Empty when the token has no customer scope or no email.",
    )


class LogoutRequest(BaseModel):
    """Tokens to end when logging out. The access token comes from the header."""

    refresh_token: str | None = Field(default=None, description="Refresh token to revoke so it cannot be used again.")
    id_token: str | None = Field(default=None, description="ID token, used to end the Okta browser session.")


class LogoutResponse(BaseModel):
    """Result of a logout."""

    revoked: list[str] = Field(default_factory=list, description="Token types that were revoked at Okta.")
    logout_url: str | None = Field(
        default=None,
        description="Open this URL in the browser to end the Okta session too. Empty when no ID token was sent.",
    )
