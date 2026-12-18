"""Forward a checked request to the backend and stream the answer back."""

from http.cookiejar import CookieJar, DefaultCookiePolicy
from urllib.parse import quote

import httpx
from fastapi import Request
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask

HOP_BY_HOP_HEADERS = frozenset(
    {
        "connection",
        "content-length",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailer",
        "transfer-encoding",
        "upgrade",
    }
)
CONNECT_TIMEOUT_SECONDS = 10.0
READ_TIMEOUT_SECONDS = 300.0


def create_backend_client(backend_url: str, transport: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient:
    """Create the HTTP client used to reach the backend.

    One client serves every caller, so it must never store cookies: a cookie
    set for one user would otherwise be sent with the next user's request.

    Args:
        backend_url: Base URL of the app behind the gateway.
        transport: Custom transport, used by tests.

    Returns:
        httpx.AsyncClient: The client.
    """
    refuse_all_cookies = CookieJar(policy=DefaultCookiePolicy(allowed_domains=[]))
    return httpx.AsyncClient(
        base_url=backend_url,
        transport=transport,
        cookies=refuse_all_cookies,
        timeout=httpx.Timeout(CONNECT_TIMEOUT_SECONDS, read=READ_TIMEOUT_SECONDS),
    )


def build_forward_headers(request: Request) -> list[tuple[str, str]]:
    """Copy the caller's headers, dropping those that belong to one connection.

    ``Host`` is kept so redirects from the backend point at the gateway.
    Forwarding headers sent by the caller are replaced, because they can be faked.

    Args:
        request: The incoming request.

    Returns:
        list[tuple[str, str]]: Headers to send to the backend.
    """
    headers = []
    for name, value in request.headers.items():
        if name in HOP_BY_HOP_HEADERS or name == "forwarded" or name.startswith("x-forwarded-"):
            continue
        headers.append((name, value))
    if request.client:
        headers.append(("x-forwarded-for", request.client.host))
    headers.append(("x-forwarded-proto", request.url.scheme))
    return headers


async def forward_request(client: httpx.AsyncClient, request: Request, path: str, body: bytes) -> StreamingResponse:
    """Send the request to the backend and stream its response.

    Args:
        client: The backend client.
        request: The incoming request.
        path: Backend path to call.
        body: The request body.

    Returns:
        StreamingResponse: The backend response.

    Raises:
        httpx.HTTPError: If the backend cannot be reached.
    """
    target = quote(path)
    if request.url.query:
        target = f"{target}?{request.url.query}"
    backend_request = client.build_request(
        request.method, target, headers=build_forward_headers(request), content=body
    )
    backend_response = await client.send(backend_request, stream=True)

    response = StreamingResponse(
        backend_response.aiter_raw(),
        status_code=backend_response.status_code,
        background=BackgroundTask(backend_response.aclose),
    )
    for name, value in backend_response.headers.multi_items():
        if name.lower() not in HOP_BY_HOP_HEADERS or name.lower() == "content-length":
            response.headers.append(name, value)
    return response
