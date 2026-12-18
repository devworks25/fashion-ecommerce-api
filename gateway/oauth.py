"""Login for desktop MCP clients, so they only need the MCP URL.

MCP clients expect to register themselves and receive the login on a local
port. Okta offers neither to anonymous clients, so the gateway stands in:

1. ``/oauth/register`` hands out the one Okta client id (a public PKCE client).
2. ``/oauth/authorize`` sends the browser to Okta, which returns to the callback
   address already registered for the app.
3. The gateway passes the code on to the client's local port.
4. ``/oauth/token`` forwards the code exchange to Okta.

The client creates the PKCE verifier, so a code is useless to anyone else.
Only local (loopback) client addresses are accepted.
"""

import base64
import binascii
import hashlib
import hmac
import json
import secrets
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
from fastapi import Request, Response
from fastapi.responses import JSONResponse, RedirectResponse

from app.core.config import get_settings
from gateway.config import get_gateway_settings

STATE_PREFIX = "mcp."
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
TOKEN_FIELDS = ("grant_type", "code", "code_verifier", "refresh_token", "scope")
OKTA_TIMEOUT_SECONDS = 10.0
# Signs the state value. It changes on restart, so an unfinished login must be started again.
STATE_KEY = secrets.token_bytes(32)


def get_public_url() -> str:
    """Return the gateway URL that clients use.

    Returns:
        str: The URL without a trailing slash.
    """
    return get_gateway_settings().public_url.rstrip("/")


def get_callback_path() -> str:
    """Return the path of the redirect address registered in Okta.

    Returns:
        str: The callback path.
    """
    return urlsplit(get_settings().okta_redirect_uri).path


def is_loopback_url(url: str) -> bool:
    """Check that a redirect address points at the user's own machine.

    Args:
        url: The client's redirect URI.

    Returns:
        bool: True for http on a loopback host.
    """
    try:
        parts = urlsplit(url)
        return parts.scheme == "http" and parts.hostname in LOOPBACK_HOSTS and "@" not in parts.netloc
    except ValueError:
        return False


def build_oauth_error(error: str, description: str, status_code: int = 400) -> JSONResponse:
    """Build an error in the OAuth format.

    Args:
        error: OAuth error code.
        description: What went wrong.
        status_code: HTTP status code.

    Returns:
        JSONResponse: The error response.
    """
    return JSONResponse(status_code=status_code, content={"error": error, "error_description": description})


def sign_state(client_redirect: str, client_state: str) -> str:
    """Pack the client's redirect address and state into a signed value.

    Args:
        client_redirect: Where the code must be sent.
        client_state: The client's own state value.

    Returns:
        str: The state to send to Okta.
    """
    content = json.dumps([client_redirect, client_state]).encode("utf-8")
    payload = base64.urlsafe_b64encode(content).decode("ascii")
    signature = hmac.new(STATE_KEY, payload.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{STATE_PREFIX}{payload}.{signature}"


def read_state(state: str) -> tuple[str, str] | None:
    """Check a signed state and unpack it.

    Args:
        state: The value Okta returned.

    Returns:
        tuple[str, str] | None: Redirect address and client state, or None if not valid.
    """
    payload, separator, signature = state.removeprefix(STATE_PREFIX).rpartition(".")
    expected = hmac.new(STATE_KEY, payload.encode("utf-8"), hashlib.sha256).hexdigest()
    if not separator or not hmac.compare_digest(signature.encode("utf-8"), expected.encode("ascii")):
        return None
    try:
        client_redirect, client_state = json.loads(base64.urlsafe_b64decode(payload))
    except (binascii.Error, ValueError):
        return None
    return client_redirect, client_state


def build_okta_scopes(requested: str) -> str:
    """Choose the scopes to ask Okta for.

    A client asks for more when a tool needs it, for example the admin scope.
    Only the store's own scopes are taken from the client. Being granted the
    admin scope is not enough for admin tools: the admin group is still checked.

    Args:
        requested: The space separated scopes the client asked for.

    Returns:
        str: The login scopes plus any store scope the client asked for.
    """
    settings = get_settings()
    scopes = (get_gateway_settings().login_scopes or settings.okta_scopes).split()
    store_scopes = (settings.okta_customer_scope, settings.okta_admin_scope)
    for scope in requested.split():
        if scope in store_scopes and scope not in scopes:
            scopes.append(scope)
    return " ".join(scopes)


def get_server_metadata() -> dict:
    """Describe the login endpoints to MCP clients (RFC 8414).

    Returns:
        dict: Authorization server metadata.
    """
    public_url = get_public_url()
    return {
        "issuer": public_url,
        "authorization_endpoint": f"{public_url}/oauth/authorize",
        "token_endpoint": f"{public_url}/oauth/token",
        "registration_endpoint": f"{public_url}/oauth/register",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
        "authorization_response_iss_parameter_supported": True,
    }


async def register_client(request: Request) -> Response:
    """Give a client the Okta client id (RFC 7591).

    Args:
        request: The registration request.

    Returns:
        Response: The client details, or an OAuth error.
    """
    try:
        details = await request.json()
        redirect_uris = details["redirect_uris"]
        if not redirect_uris or not all(is_loopback_url(str(url)) for url in redirect_uris):
            return build_oauth_error("invalid_redirect_uri", "Only local redirect addresses are allowed.")
    except (ValueError, KeyError, TypeError):
        return build_oauth_error("invalid_client_metadata", "Send JSON with a redirect_uris list.")

    return JSONResponse(
        status_code=201,
        content={
            "client_id": get_settings().okta_client_id,
            "redirect_uris": redirect_uris,
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
        },
    )


def start_authorization(request: Request) -> Response:
    """Send the user's browser to the Okta login page.

    The gateway chooses the redirect address and which scopes may be asked for.

    Args:
        request: The authorization request.

    Returns:
        Response: A redirect to Okta, or an OAuth error.
    """
    settings = get_settings()
    query = request.query_params
    client_redirect = query.get("redirect_uri", "")
    if query.get("client_id") != settings.okta_client_id or not is_loopback_url(client_redirect):
        return build_oauth_error("invalid_request", "Unknown client or redirect address.")
    if query.get("response_type") != "code" or query.get("code_challenge_method") != "S256":
        return build_oauth_error("invalid_request", "Only the code flow with PKCE S256 is supported.")

    okta_query = {
        "client_id": settings.okta_client_id,
        "response_type": "code",
        "redirect_uri": settings.okta_redirect_uri,
        "scope": build_okta_scopes(query.get("scope", "")),
        "state": sign_state(client_redirect, query.get("state", "")),
        "code_challenge": query.get("code_challenge", ""),
        "code_challenge_method": "S256",
    }
    login_prompt = get_gateway_settings().login_prompt
    if login_prompt:
        okta_query["prompt"] = login_prompt
    return RedirectResponse(f"{settings.okta_authorize_url}?{urlencode(okta_query)}", status_code=302)


def relay_callback(request: Request) -> Response:
    """Pass Okta's answer on to the client waiting on the user's machine.

    Args:
        request: The callback from Okta.

    Returns:
        Response: A redirect to the client, or an OAuth error.
    """
    unpacked = read_state(request.query_params.get("state", ""))
    if unpacked is None:
        return build_oauth_error("invalid_request", "This login has expired. Please start it again.")

    client_redirect, client_state = unpacked
    answer = {"state": client_state, "iss": get_public_url()}
    for name in ("code", "error", "error_description"):
        if name in request.query_params:
            answer[name] = request.query_params[name]
    separator = "&" if "?" in client_redirect else "?"
    return RedirectResponse(f"{client_redirect}{separator}{urlencode(answer)}", status_code=302)


async def exchange_token(request: Request) -> Response:
    """Forward a code exchange or token refresh to Okta.

    Args:
        request: The token request.

    Returns:
        Response: Okta's answer.
    """
    settings = get_settings()
    form = parse_qs((await request.body()).decode("utf-8", errors="replace"))
    data = {name: form[name][0] for name in TOKEN_FIELDS if name in form}
    if data.get("grant_type") not in ("authorization_code", "refresh_token"):
        return build_oauth_error("unsupported_grant_type", "Only authorization_code and refresh_token are supported.")
    data["client_id"] = settings.okta_client_id
    if data["grant_type"] == "authorization_code":
        data["redirect_uri"] = settings.okta_redirect_uri

    try:
        async with httpx.AsyncClient(transport=request.app.state.okta_transport, timeout=OKTA_TIMEOUT_SECONDS) as okta:
            answer = await okta.post(settings.okta_token_url, data=data, headers={"Accept": "application/json"})
    except httpx.HTTPError:
        return build_oauth_error("temporarily_unavailable", "Could not reach Okta.", 503)

    return Response(
        content=answer.content,
        status_code=answer.status_code,
        media_type=answer.headers.get("content-type", "application/json"),
        headers={"Cache-Control": "no-store"},
    )
