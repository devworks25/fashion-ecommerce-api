"""MCP gateway: the single public entry point, responsible for login.

MCP requests need a valid Okta access token and are refused here otherwise.
REST requests are passed through, and the app checks them as before.
Run with:  uvicorn gateway.main:app --port 8000
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from app.auth.service import authenticate_token, ensure_customer_access
from app.core.config import get_settings
from app.core.exceptions import AuthenticationError, InsufficientScopeError, StoreError, build_error_body
from gateway.config import get_gateway_settings
from gateway.oauth import (
    STATE_PREFIX,
    exchange_token,
    get_callback_path,
    get_public_url,
    get_server_metadata,
    register_client,
    relay_callback,
    start_authorization,
)
from gateway.proxy import create_backend_client, forward_request

logger = logging.getLogger(__name__)

FORWARDED_METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
METADATA_PATH = "/.well-known/oauth-protected-resource"


def is_mcp_path(path: str) -> bool:
    """Check whether a path belongs to the MCP server.

    Args:
        path: The request path.

    Returns:
        bool: True for ``/mcp`` and anything below it.
    """
    return path == "/mcp" or path.startswith("/mcp/")


def has_dot_segment(path: str) -> bool:
    """Check for ``.`` or ``..``, which could reach a route other than the one checked.

    Args:
        path: The decoded request path.

    Returns:
        bool: True when the path must be refused.
    """
    segments = path.split("/")
    return "." in segments or ".." in segments


def check_login(authorization: str) -> None:
    """Verify the Bearer token of an MCP request.

    Args:
        authorization: The ``Authorization`` header value.

    Raises:
        AuthenticationError: If the token is missing or not valid.
        InsufficientScopeError: If the token lacks the customer scope.
    """
    scheme, separator, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise AuthenticationError("Please log in. A Bearer access token is required.")
    ensure_customer_access(authenticate_token(token.strip()))


def build_login_error(error: StoreError) -> JSONResponse:
    """Build the answer that tells an MCP client to log in.

    Args:
        error: The auth error.

    Returns:
        JSONResponse: The error with a ``WWW-Authenticate`` header.
    """
    metadata = f'resource_metadata="{get_public_url()}{METADATA_PATH}/mcp"'
    challenge = f'Bearer {metadata}, scope="{get_settings().okta_customer_scope}"'
    if isinstance(error, InsufficientScopeError):
        challenge = f'Bearer error="insufficient_scope", scope="{error.required_scope}", {metadata}'
    return JSONResponse(
        status_code=error.status_code,
        content=build_error_body(error.error_code, error.message),
        headers={"WWW-Authenticate": challenge},
    )


async def handle_request(request: Request) -> Response:
    """Check the login of one request and forward it to the app.

    Args:
        request: The incoming request.

    Returns:
        Response: The app's response, or a gateway error.
    """
    path = request.scope["path"]
    if has_dot_segment(path):
        return JSONResponse(status_code=404, content=build_error_body("not_found", "Unknown path."))

    # An MCP login returns to the same address as the API login; the state tells them apart.
    if path == get_callback_path() and request.query_params.get("state", "").startswith(STATE_PREFIX):
        return relay_callback(request)

    if is_mcp_path(path) and request.method != "OPTIONS":
        try:
            await run_in_threadpool(check_login, request.headers.get("authorization", ""))
        except StoreError as error:
            return build_login_error(error)

    # The app mounts MCP at "/mcp/", so send "/mcp" there directly instead of redirecting.
    backend_path = "/mcp/" if path == "/mcp" else path
    try:
        return await forward_request(request.app.state.backend_client, request, backend_path, await request.body())
    except httpx.HTTPError:
        logger.exception("Backend request failed: %s", request.method)
        message = "The store is not available right now."
        return JSONResponse(status_code=502, content=build_error_body("backend_unavailable", message))


def get_resource_metadata() -> dict:
    """Tell MCP clients where to log in (RFC 9728).

    Returns:
        dict: Protected resource metadata.
    """
    settings = get_settings()
    return {
        "resource": f"{get_public_url()}/mcp/",
        "authorization_servers": [get_public_url()],
        "scopes_supported": [settings.okta_customer_scope, settings.okta_admin_scope],
        "bearer_methods_supported": ["header"],
    }


def check_gateway_health() -> dict:
    """Report that the gateway is running.

    Returns:
        dict: The status.
    """
    return {"status": "ok"}


@asynccontextmanager
async def manage_lifespan(gateway: FastAPI) -> AsyncIterator[None]:
    """Close the backend client when the gateway stops.

    Args:
        gateway: The gateway app.

    Yields:
        None
    """
    yield
    await gateway.state.backend_client.aclose()


def create_gateway(
    backend_transport: httpx.AsyncBaseTransport | None = None,
    okta_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    """Build the gateway application.

    Args:
        backend_transport: Custom transport to the app, used by tests.
        okta_transport: Custom transport to Okta, used by tests.

    Returns:
        FastAPI: The configured gateway.
    """
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    gateway = FastAPI(title="Fashion Store Gateway", docs_url=None, redoc_url=None, openapi_url=None,
                      lifespan=manage_lifespan)
    gateway.state.backend_client = create_backend_client(get_gateway_settings().backend_url, backend_transport)
    gateway.state.okta_transport = okta_transport

    for metadata_path in (METADATA_PATH, f"{METADATA_PATH}/mcp"):
        gateway.add_api_route(metadata_path, get_resource_metadata, methods=["GET"])
    gateway.add_api_route("/.well-known/oauth-authorization-server", get_server_metadata, methods=["GET"])
    gateway.add_api_route("/oauth/register", register_client, methods=["POST"])
    gateway.add_api_route("/oauth/authorize", start_authorization, methods=["GET"])
    gateway.add_api_route("/oauth/token", exchange_token, methods=["POST"])
    gateway.add_api_route("/gateway/health", check_gateway_health, methods=["GET"])
    gateway.add_api_route("/{full_path:path}", handle_request, methods=FORWARDED_METHODS)
    return gateway


app = create_gateway()
