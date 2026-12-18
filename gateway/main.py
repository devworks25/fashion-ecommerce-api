"""MCP gateway: the single public entry point.

MCP requests pass an origin check, a rate limit and a login check before they are forwarded.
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

from app.core.config import get_settings
from app.core.exceptions import AuthenticationError, InsufficientScopeError, StoreError, build_error_body
from gateway.access import AccessLevel, check_access, get_request_access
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
from gateway.rate_limit import RateLimiter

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


def is_allowed_origin(origin: str | None) -> bool:
    """Check the ``Origin`` header, which browsers send and desktop clients usually do not.

    Args:
        origin: The header value, or None.

    Returns:
        bool: True when the request may continue.
    """
    return origin is None or origin == get_public_url() or origin in get_settings().cors_origin_list


def get_required_access(method: str, body: bytes) -> AccessLevel:
    """Return the login an MCP request needs.

    Args:
        method: The HTTP method.
        body: The request body.

    Returns:
        AccessLevel: The access needed.

    Raises:
        ValueError: If a POST body is not valid JSON.
    """
    required = AccessLevel.PUBLIC
    if method == "POST":
        required = get_request_access(body)
    if get_gateway_settings().mcp_require_login:
        required = max(required, AccessLevel.CUSTOMER)
    return required


def build_login_error(error: StoreError) -> JSONResponse:
    """Build the answer that tells an MCP client to log in.

    Args:
        error: The auth error.

    Returns:
        JSONResponse: The error with a ``WWW-Authenticate`` header.
    """
    metadata = f'resource_metadata="{get_public_url()}{METADATA_PATH}/mcp"'
    headers = None
    if isinstance(error, AuthenticationError):
        headers = {"WWW-Authenticate": f'Bearer {metadata}, scope="{get_settings().okta_customer_scope}"'}
    if isinstance(error, InsufficientScopeError):
        challenge = f'Bearer error="insufficient_scope", scope="{error.required_scope}", {metadata}'
        headers = {"WWW-Authenticate": challenge}
    return JSONResponse(
        status_code=error.status_code,
        content=build_error_body(error.error_code, error.message),
        headers=headers,
    )


async def check_mcp_request(request: Request, body: bytes) -> JSONResponse | None:
    """Apply the origin, rate limit and login checks to one MCP request.

    Args:
        request: The incoming request.
        body: The request body.

    Returns:
        JSONResponse | None: The refusal, or None when the request may be forwarded.
    """
    if not is_allowed_origin(request.headers.get("origin")):
        message = "This origin is not allowed."
        return JSONResponse(status_code=403, content=build_error_body("forbidden_origin", message))
    # Browsers send OPTIONS without a token before the real request.
    if request.method == "OPTIONS":
        return None

    client_host = request.client.host if request.client else "unknown"
    if not request.app.state.rate_limiter.allow(client_host):
        headers = {"Retry-After": str(get_gateway_settings().rate_limit_seconds)}
        content = build_error_body("rate_limited", "Too many requests.")
        return JSONResponse(status_code=429, content=content, headers=headers)

    try:
        required = get_required_access(request.method, body)
    except (ValueError, RecursionError):
        return JSONResponse(status_code=400, content=build_error_body("bad_request", "The body is not valid JSON."))
    try:
        await run_in_threadpool(check_access, request.headers.get("authorization", ""), required)
    except StoreError as error:
        return build_login_error(error)
    return None


async def handle_request(request: Request) -> Response:
    """Check one request and forward it to the app.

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

    body = await request.body()
    if is_mcp_path(path):
        refusal = await check_mcp_request(request, body)
        if refusal:
            return refusal

    # The app mounts MCP at "/mcp/", so send "/mcp" there directly instead of redirecting.
    backend_path = "/mcp/" if path == "/mcp" else path
    try:
        return await forward_request(request.app.state.backend_client, request, backend_path, body)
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
    settings = get_gateway_settings()
    gateway.state.rate_limiter = RateLimiter(settings.rate_limit_requests, settings.rate_limit_seconds)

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
