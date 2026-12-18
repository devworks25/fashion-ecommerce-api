"""Tests for the gateway login check and forwarding."""

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app
from gateway.main import create_gateway
from tests.conftest import make_token


@pytest.fixture
def received() -> list:
    """Collect the requests that reach the fake app.

    Returns:
        list: The forwarded requests.
    """
    return []


@pytest.fixture
def gateway_client(received: list) -> TestClient:
    """Return a client for a gateway in front of a fake app.

    Args:
        received: List that collects the requests.

    Returns:
        TestClient: The gateway client.
    """

    def answer_backend(request: httpx.Request) -> httpx.Response:
        """Record the request and set a cookie."""
        received.append(request)
        headers = {"Set-Cookie": "session=user-one"}
        return httpx.Response(200, stream=httpx.ByteStream(b"{}"), headers=headers)

    return TestClient(create_gateway(httpx.MockTransport(answer_backend)))


def test_mcp_without_token_gets_401(gateway_client, received):
    """The 401 tells the client where to log in, and nothing is forwarded."""
    response = gateway_client.post("/mcp/", json={})
    assert response.status_code == 401
    assert "resource_metadata=" in response.headers["WWW-Authenticate"]
    assert received == []


def test_mcp_with_invalid_token_gets_401(gateway_client, received):
    """A bad token is refused."""
    response = gateway_client.post("/mcp/", json={}, headers={"Authorization": "Bearer junk"})
    assert response.status_code == 401
    assert received == []


def test_mcp_with_token_is_forwarded(gateway_client, received, okta_keys):
    """A logged in request reaches the app with its token."""
    token = make_token(okta_keys)
    response = gateway_client.post("/mcp", json={}, headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert received[0].url.path == "/mcp/"
    assert received[0].headers["Authorization"] == f"Bearer {token}"


def test_dot_segments_cannot_skip_the_check(gateway_client, received):
    """A path cannot pose as REST and end up at MCP."""
    assert gateway_client.post("/api/v1/%2e%2e/%2e%2e/mcp/", json={}).status_code == 404
    assert received == []


def test_cookies_are_not_shared_between_callers(gateway_client, received):
    """A cookie set for one caller is never sent with the next request."""
    gateway_client.get("/api/v1/categories")
    gateway_client.cookies.clear()
    gateway_client.get("/api/v1/categories")
    assert "cookie" not in received[-1].headers


def test_rest_api_works_through_the_gateway():
    """The app still protects its own REST routes."""
    client = TestClient(create_gateway(httpx.ASGITransport(app=app)))
    assert client.get("/api/v1/categories").status_code == 200
    assert client.get("/api/v1/cart").status_code == 401
