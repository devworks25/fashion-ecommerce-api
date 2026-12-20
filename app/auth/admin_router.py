"""Separate admin login: its own start and callback paths, for store admins only."""

from fastapi import APIRouter, Query, Response
from fastapi.responses import RedirectResponse

from app.auth import login_store, service
from app.auth.schemas import LoginResponse, TokenResponse
from app.core.config import get_settings
from app.core.exceptions import AuthenticationError

router = APIRouter()


@router.get("/login", response_model=LoginResponse, summary="Start admin login")
def start_admin_login(redirect: bool = Query(True, description="Redirect the browser straight to Okta.")):
    """Start an Okta PKCE login that asks for the customer and admin scopes.

    Okta always shows the sign-in form, so an earlier customer session is not reused.

    Args:
        redirect: When false, return the login URL instead of redirecting to Okta.

    Returns:
        LoginResponse | RedirectResponse: A redirect to Okta, or the login URL and code verifier.
    """
    code_verifier = service.generate_code_verifier()
    state = service.generate_random_state()
    authorization_url = service.build_authorization_url(
        state,
        service.create_code_challenge(code_verifier),
        service.generate_random_state(),
        include_admin_scope=True,
        redirect_uri=get_settings().okta_admin_redirect_uri,
        prompt="login",
    )
    login_store.save_code_verifier(state, code_verifier)

    if redirect:
        return RedirectResponse(authorization_url)
    return LoginResponse(authorization_url=authorization_url, state=state, code_verifier=code_verifier)


@router.get("/callback", response_model=TokenResponse, summary="Admin login callback")
def handle_admin_callback(
    response: Response,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    error_description: str | None = None,
):
    """Finish the admin login and return tokens, only when the user is an admin.

    Args:
        response: Response used to stop the tokens being cached.
        code: Authorization code from Okta.
        state: State value from Okta.
        error: Error code from Okta, if the login failed.
        error_description: Error text from Okta.

    Returns:
        TokenResponse: The Okta tokens.

    Raises:
        AuthenticationError: If Okta returned an error or the state is unknown.
        ForbiddenError: If the user lacks the admin scope or is not in the admin group.
    """
    if error:
        raise AuthenticationError(error_description or "Okta login failed.", details={"okta_error": error})
    if not code or not state:
        raise AuthenticationError("Missing code or state in the callback.")
    code_verifier = login_store.take_code_verifier(state)
    if not code_verifier:
        raise AuthenticationError("Login session expired or state does not match. Please start the login again.")

    tokens = service.exchange_code_for_tokens(code, code_verifier, get_settings().okta_admin_redirect_uri)
    service.ensure_admin_access(service.authenticate_token(tokens.access_token))
    response.headers["Cache-Control"] = "no-store"
    return tokens
