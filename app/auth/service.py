"""Okta PKCE helpers, token exchange and JWT verification against Okta JWKS."""

import base64
import hashlib
import secrets
import threading
import time
from urllib.parse import urlencode

import httpx
from jose import JWTError, jwt

from app.auth.schemas import CurrentCustomer, LogoutResponse, PostLoginResponse, TokenResponse
from app.core.config import get_settings
from app.core.exceptions import AuthenticationError, InsufficientScopeError, PermissionDeniedError
from app.customer.service import get_or_create_customer

HTTP_TIMEOUT_SECONDS = 10.0


def generate_code_verifier() -> str:
    """Create a random PKCE code verifier (RFC 7636).

    Returns:
        str: An 86 character URL safe random string.
    """
    return secrets.token_urlsafe(64)


def create_code_challenge(code_verifier: str) -> str:
    """Create the S256 code challenge for a code verifier.

    Args:
        code_verifier: The random PKCE verifier.

    Returns:
        str: Base64 URL encoded SHA-256 hash without padding.
    """
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def generate_random_state() -> str:
    """Create a random value for the OAuth ``state`` or ``nonce`` parameter.

    Returns:
        str: A URL safe random string.
    """
    return secrets.token_urlsafe(32)


def build_login_scopes(include_admin_scope: bool = False) -> str:
    """Build the scope string to ask Okta for at login.

    Args:
        include_admin_scope: Also ask for the admin scope.

    Returns:
        str: Space separated scopes.
    """
    settings = get_settings()
    scopes = settings.okta_scopes.split()
    if settings.okta_customer_scope not in scopes:
        scopes.append(settings.okta_customer_scope)
    if include_admin_scope and settings.okta_admin_scope not in scopes:
        scopes.append(settings.okta_admin_scope)
    return " ".join(scopes)


def build_authorization_url(
    state: str,
    code_challenge: str,
    nonce: str,
    include_admin_scope: bool = False,
    redirect_uri: str | None = None,
    prompt: str | None = None,
) -> str:
    """Build the Okta authorize URL for the PKCE login flow.

    Args:
        state: Random value to protect against CSRF.
        code_challenge: S256 challenge made from the code verifier.
        nonce: Random value echoed back inside the ID token.
        include_admin_scope: Also ask for the admin scope.
        redirect_uri: Where Okta sends the browser back, defaults to the configured one.
        prompt: Okta prompt value, for example "login" to always ask for a password.

    Returns:
        str: The full Okta authorization URL.
    """
    settings = get_settings()
    params = {
        "client_id": settings.okta_client_id,
        "response_type": "code",
        "scope": build_login_scopes(include_admin_scope),
        "redirect_uri": redirect_uri or settings.okta_redirect_uri,
        "state": state,
        "nonce": nonce,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    if prompt:
        params["prompt"] = prompt
    return f"{settings.okta_authorize_url}?{urlencode(params)}"


def post_to_token_endpoint(form_data: dict) -> TokenResponse:
    """Send a request to the Okta token endpoint and read the tokens.

    Args:
        form_data: Form fields for the token request.

    Returns:
        TokenResponse: The tokens issued by Okta.

    Raises:
        AuthenticationError: If Okta rejects the request or cannot be reached.
    """
    settings = get_settings()
    form_data["client_id"] = settings.okta_client_id
    if settings.okta_client_secret:
        form_data["client_secret"] = settings.okta_client_secret

    try:
        response = httpx.post(
            settings.okta_token_url,
            data=form_data,
            headers={"Accept": "application/json"},
            timeout=HTTP_TIMEOUT_SECONDS,
        )
    except httpx.HTTPError as error:
        raise AuthenticationError("Could not reach Okta. Please try again.") from error

    if response.status_code != 200:
        body = response.json() if response.content else {}
        message = body.get("error_description", "Okta rejected the token request.")
        raise AuthenticationError(message, details={"okta_error": body.get("error")})

    return TokenResponse(**response.json())


def exchange_code_for_tokens(code: str, code_verifier: str, redirect_uri: str | None = None) -> TokenResponse:
    """Exchange an authorization code and PKCE verifier for tokens.

    Args:
        code: Authorization code returned by Okta.
        code_verifier: The verifier that matches the original challenge.
        redirect_uri: Redirect URI used at login, defaults to the configured one.

    Returns:
        TokenResponse: Access, ID and refresh tokens.
    """
    settings = get_settings()
    form_data = {
        "grant_type": "authorization_code",
        "code": code,
        "code_verifier": code_verifier,
        "redirect_uri": redirect_uri or settings.okta_redirect_uri,
    }
    return post_to_token_endpoint(form_data)


def refresh_access_token(refresh_token: str) -> TokenResponse:
    """Get new tokens using a refresh token.

    Args:
        refresh_token: The refresh token from an earlier login.

    Returns:
        TokenResponse: The new tokens, with the same scopes as before.
    """
    form_data = {
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
    }
    return post_to_token_endpoint(form_data)


class JwksCache:
    """Keeps Okta signing keys in memory and refreshes them when needed.

    Keys are fetched again when the cache is older than the configured time,
    or when a token uses a key id that is not in the cache (key rotation).
    """

    def __init__(self):
        """Create an empty cache."""
        self.keys: dict[str, dict] = {}
        self.fetched_at = 0.0
        self.lock = threading.Lock()

    def fetch_keys(self) -> None:
        """Download the current key set from Okta.

        Raises:
            AuthenticationError: If the keys cannot be downloaded.
        """
        settings = get_settings()
        try:
            response = httpx.get(settings.okta_jwks_url, timeout=HTTP_TIMEOUT_SECONDS)
            response.raise_for_status()
        except httpx.HTTPError as error:
            raise AuthenticationError("Could not load Okta signing keys.") from error

        new_keys = {}
        for key in response.json().get("keys", []):
            new_keys[key["kid"]] = key
        self.keys = new_keys
        self.fetched_at = time.time()

    def get_key(self, key_id: str) -> dict:
        """Return the signing key for a key id.

        Args:
            key_id: The ``kid`` value from the token header.

        Returns:
            dict: The JSON Web Key.

        Raises:
            AuthenticationError: If no key matches the key id.
        """
        settings = get_settings()
        with self.lock:
            cache_is_old = time.time() - self.fetched_at > settings.jwks_cache_seconds
            if cache_is_old or key_id not in self.keys:
                self.fetch_keys()
            key = self.keys.get(key_id)

        if key is None:
            raise AuthenticationError("Token was signed with an unknown key.")
        return key

    def clear(self) -> None:
        """Remove all cached keys."""
        with self.lock:
            self.keys = {}
            self.fetched_at = 0.0


jwks_cache = JwksCache()


def verify_access_token(token: str) -> dict:
    """Verify an Okta access token and return its claims.

    Checks the signature, expiry, issuer and audience.

    Args:
        token: The raw JWT access token.

    Returns:
        dict: The verified token claims.

    Raises:
        AuthenticationError: If the token is not valid.
    """
    settings = get_settings()
    try:
        header = jwt.get_unverified_header(token)
    except JWTError as error:
        raise AuthenticationError("Token is not a valid JWT.") from error

    key_id = header.get("kid")
    if not key_id:
        raise AuthenticationError("Token header has no key id.")
    if header.get("alg") != "RS256":
        raise AuthenticationError("Token uses an unsupported algorithm.")

    signing_key = jwks_cache.get_key(key_id)
    try:
        claims = jwt.decode(
            token,
            signing_key,
            algorithms=["RS256"],
            audience=settings.okta_audience,
            issuer=settings.okta_issuer,
        )
    except JWTError as error:
        raise AuthenticationError(f"Token is not valid: {error}") from error
    return claims


def build_current_customer(claims: dict) -> CurrentCustomer:
    """Create the CurrentCustomer model from verified token claims.

    Okta access tokens put the login (email) in ``sub`` and the Okta user id
    in ``uid``, so ``uid`` is used as the customer id when present.

    Args:
        claims: Verified access token claims.

    Returns:
        CurrentCustomer: The logged in customer.
    """
    settings = get_settings()
    groups = claims.get("groups") or []
    scopes = claims.get("scp") or []
    if isinstance(scopes, str):
        scopes = scopes.split()

    email = claims.get("email")
    if not email and "@" in str(claims.get("sub", "")):
        email = claims.get("sub")

    return CurrentCustomer(
        customer_id=claims.get("uid") or claims["sub"],
        subject=claims["sub"],
        email=email,
        groups=groups,
        scopes=scopes,
        is_admin=settings.okta_admin_group in groups,
    )


def authenticate_token(token: str) -> CurrentCustomer:
    """Verify a token and return the customer it belongs to.

    Args:
        token: The raw JWT access token.

    Returns:
        CurrentCustomer: The logged in customer.
    """
    claims = verify_access_token(token)
    return build_current_customer(claims)


def has_scope(customer: CurrentCustomer, scope: str) -> bool:
    """Check whether the token carries a scope.

    Args:
        customer: The verified customer.
        scope: The scope to look for.

    Returns:
        bool: True when the scope is in the token.
    """
    return scope in customer.scopes


def ensure_customer_access(customer: CurrentCustomer) -> CurrentCustomer:
    """Allow shopping actions only with the customer scope.

    Args:
        customer: The verified customer.

    Returns:
        CurrentCustomer: The same customer.

    Raises:
        InsufficientScopeError: If the customer scope is missing.
    """
    required_scope = get_settings().okta_customer_scope
    if not has_scope(customer, required_scope):
        raise InsufficientScopeError(required_scope)
    return customer


def ensure_admin_access(customer: CurrentCustomer) -> CurrentCustomer:
    """Allow admin actions only with the admin scope and the admin group.

    The scope says the app asked for admin rights; the group says this
    user is allowed to have them. Both are needed.

    Args:
        customer: The verified customer.

    Returns:
        CurrentCustomer: The same customer.

    Raises:
        InsufficientScopeError: If the admin scope is missing.
        PermissionDeniedError: If the user is not in the admin group.
    """
    settings = get_settings()
    if not has_scope(customer, settings.okta_admin_scope):
        raise InsufficientScopeError(settings.okta_admin_scope)
    if not customer.is_admin:
        raise PermissionDeniedError("This action needs store admin access.")
    return customer


def read_id_token_claims(id_token: str | None) -> dict:
    """Read the claims of the ID token that came back with the access token.

    The ID token came straight from the Okta token endpoint over HTTPS, so
    its claims are only read here, not used for access decisions.

    Args:
        id_token: The raw ID token, or None.

    Returns:
        dict: The claims, or an empty dict when there is no readable token.
    """
    if not id_token:
        return {}
    try:
        return jwt.get_unverified_claims(id_token)
    except JWTError:
        return {}


def build_post_login_response(tokens: TokenResponse) -> PostLoginResponse:
    """Verify the new access token and add the store profile to the tokens.

    The profile is created on first login from the ID token claims, so the
    user can shop right away without calling POST /customers/me.

    Args:
        tokens: Tokens returned by Okta.

    Returns:
        PostLoginResponse: The tokens, who the user is, and their profile.
    """
    customer = authenticate_token(tokens.access_token)
    id_claims = read_id_token_claims(tokens.id_token)

    profile = None
    profile_created = False
    if has_scope(customer, get_settings().okta_customer_scope):
        profile, profile_created = get_or_create_customer(customer, id_claims)

    return PostLoginResponse(
        **tokens.model_dump(),
        customer_id=customer.customer_id,
        email=customer.email or id_claims.get("email"),
        scopes=customer.scopes,
        is_admin=customer.is_admin,
        profile_created=profile_created,
        customer=profile,
    )


def revoke_token(token: str, token_type_hint: str) -> None:
    """Revoke an access or refresh token at Okta.

    Args:
        token: The token to revoke.
        token_type_hint: "access_token" or "refresh_token".

    Raises:
        AuthenticationError: If Okta rejects the request or cannot be reached.
    """
    settings = get_settings()
    form_data = {
        "token": token,
        "token_type_hint": token_type_hint,
        "client_id": settings.okta_client_id,
    }
    if settings.okta_client_secret:
        form_data["client_secret"] = settings.okta_client_secret

    try:
        response = httpx.post(
            settings.okta_revoke_url,
            data=form_data,
            headers={"Accept": "application/json"},
            timeout=HTTP_TIMEOUT_SECONDS,
        )
    except httpx.HTTPError as error:
        raise AuthenticationError("Could not reach Okta to log out. Please try again.") from error

    if response.status_code != 200:
        body = response.json() if response.content else {}
        message = body.get("error_description", "Okta could not revoke the token.")
        raise AuthenticationError(message, details={"okta_error": body.get("error")})


def build_logout_url(id_token: str) -> str:
    """Build the Okta URL that ends the user's browser session.

    Args:
        id_token: The ID token from the login.

    Returns:
        str: The Okta logout URL.
    """
    settings = get_settings()
    params = {"id_token_hint": id_token}
    if settings.okta_post_logout_redirect_uri:
        params["post_logout_redirect_uri"] = settings.okta_post_logout_redirect_uri
    return f"{settings.okta_logout_url}?{urlencode(params)}"


def logout(access_token: str, refresh_token: str | None, id_token: str | None) -> LogoutResponse:
    """Revoke the user's tokens at Okta and give back the browser logout URL.

    Args:
        access_token: The current access token.
        refresh_token: The refresh token, if the client has one.
        id_token: The ID token, if the client has one.

    Returns:
        LogoutResponse: What was revoked and the Okta logout URL.
    """
    revoked = []
    if refresh_token:
        revoke_token(refresh_token, "refresh_token")
        revoked.append("refresh_token")

    revoke_token(access_token, "access_token")
    revoked.append("access_token")

    logout_url = None
    if id_token:
        logout_url = build_logout_url(id_token)
    return LogoutResponse(revoked=revoked, logout_url=logout_url)
