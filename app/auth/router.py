"""Auth endpoints: start Okta PKCE login, handle the callback, exchange and refresh tokens."""

import base64
import binascii
import json

from fastapi import APIRouter, Cookie, Depends, Query, Response
from fastapi.responses import RedirectResponse
from fastapi.security import HTTPAuthorizationCredentials

from app.auth import service
from app.auth.dependencies import bearer_scheme, get_token_customer
from app.auth.schemas import (
    CurrentCustomer,
    LoginResponse,
    LogoutRequest,
    LogoutResponse,
    PostLoginResponse,
    RefreshTokenRequest,
    TokenExchangeRequest,
    TokenResponse,
)
from app.core.config import get_settings
from app.core.exceptions import AuthenticationError

router = APIRouter()

PKCE_COOKIE_NAME = "okta_pkce"
PKCE_COOKIE_MAX_AGE = 600


@router.get("/login", response_model=LoginResponse, summary="Start Okta login with PKCE")
def start_login(
    response: Response,
    redirect: bool = Query(False, description="Redirect the browser straight to Okta."),
    admin: bool = Query(False, description="Also ask for the admin scope (for store admins)."),
):
    """Create a PKCE verifier and challenge and return the Okta login URL.

    The verifier and state are kept in a short lived HttpOnly cookie so the
    callback can finish the login without any server side session store.

    Args:
        response: Response used to set the PKCE cookie.
        redirect: When true, answer with a 307 redirect to Okta.
        admin: When true, the admin scope is requested too.

    Returns:
        LoginResponse | RedirectResponse: The login URL or a redirect to it.
    """
    settings = get_settings()
    code_verifier = service.generate_code_verifier()
    state = service.generate_random_state()
    nonce = service.generate_random_state()
    code_challenge = service.create_code_challenge(code_verifier)
    authorization_url = service.build_authorization_url(state, code_challenge, nonce, admin)

    cookie_json = json.dumps({"state": state, "code_verifier": code_verifier})
    cookie_value = base64.urlsafe_b64encode(cookie_json.encode("utf-8")).decode("ascii")
    cookie_options = {
        "key": PKCE_COOKIE_NAME,
        "value": cookie_value,
        "max_age": PKCE_COOKIE_MAX_AGE,
        "httponly": True,
        "secure": settings.pkce_cookie_secure,
        "samesite": "lax",
        "path": "/api/v1/auth",
    }

    if redirect:
        redirect_response = RedirectResponse(authorization_url)
        redirect_response.set_cookie(**cookie_options)
        return redirect_response

    response.set_cookie(**cookie_options)
    return LoginResponse(authorization_url=authorization_url, state=state)


@router.get("/callback", response_model=PostLoginResponse, summary="Okta redirect callback")
def handle_callback(
    response: Response,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    error_description: str | None = None,
    okta_pkce: str | None = Cookie(default=None),
):
    """Finish the login: check state, then trade the code and verifier for tokens.

    Args:
        response: Response used to delete the PKCE cookie.
        code: Authorization code from Okta.
        state: State value from Okta.
        error: Error code from Okta, if the login failed.
        error_description: Error text from Okta.
        okta_pkce: The PKCE cookie set by the login endpoint.

    Returns:
        PostLoginResponse: The Okta tokens and the store profile.

    Raises:
        AuthenticationError: If Okta returned an error or the state is wrong.
    """
    if error:
        raise AuthenticationError(error_description or "Okta login failed.", details={"okta_error": error})
    if not code or not state:
        raise AuthenticationError("Missing code or state in the callback.")
    if not okta_pkce:
        raise AuthenticationError("Login session expired. Please start the login again.")

    try:
        saved = json.loads(base64.urlsafe_b64decode(okta_pkce.encode("ascii")))
    except (binascii.Error, ValueError) as decode_error:
        raise AuthenticationError("Login session is not valid. Please log in again.") from decode_error

    if saved.get("state") != state:
        raise AuthenticationError("State does not match. Please start the login again.")

    tokens = service.exchange_code_for_tokens(code, saved["code_verifier"])
    response.delete_cookie(PKCE_COOKIE_NAME, path="/api/v1/auth")
    return service.build_post_login_response(tokens)


@router.post("/token", response_model=PostLoginResponse, summary="Exchange code + verifier (native apps)")
def exchange_token(request: TokenExchangeRequest):
    """Exchange a code for tokens when the client app made its own PKCE verifier.

    Mobile and single page apps that run PKCE themselves call this endpoint.

    Args:
        request: The code, verifier and redirect URI.

    Returns:
        PostLoginResponse: The Okta tokens and the store profile.
    """
    tokens = service.exchange_code_for_tokens(request.code, request.code_verifier, request.redirect_uri)
    return service.build_post_login_response(tokens)


@router.post("/refresh", response_model=TokenResponse, summary="Refresh tokens")
def refresh_token(request: RefreshTokenRequest):
    """Get a fresh access token with a refresh token.

    Args:
        request: Body with the refresh token.

    Returns:
        TokenResponse: The new tokens.
    """
    return service.refresh_access_token(request.refresh_token)


@router.get("/me", response_model=CurrentCustomer, summary="Who am I")
def read_current_user(customer: CurrentCustomer = Depends(get_token_customer)):
    """Return the identity and scopes in the current access token. Needs no scope.

    Args:
        customer: The logged in customer.

    Returns:
        CurrentCustomer: The verified identity.
    """
    return customer


@router.post("/logout", response_model=LogoutResponse, summary="Log out")
def logout(
    request: LogoutRequest,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
):
    """Log out: revoke the tokens at Okta and return the Okta logout URL.

    Send the access token in the Authorization header. Send the refresh token
    so it cannot get new access tokens, and the ID token to also end the Okta
    browser session.

    Args:
        request: The refresh token and ID token to end.
        credentials: The Bearer access token.

    Returns:
        LogoutResponse: What was revoked and the Okta logout URL.

    Raises:
        AuthenticationError: If the access token is missing or not valid.
    """
    if credentials is None or not credentials.credentials:
        raise AuthenticationError("Please log in. A Bearer access token is required.")
    access_token = credentials.credentials
    service.authenticate_token(access_token)
    return service.logout(access_token, request.refresh_token, request.id_token)
