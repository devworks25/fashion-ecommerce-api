"""Tests for the gateway login check and forwarding."""

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app
from gateway.config import get_gateway_settings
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


def build_tool_call(tool_name: str) -> dict:
    """Build a JSON-RPC tool call.

    Args:
        tool_name: The tool to call.

    Returns:
        dict: The message.
    """
    return {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool_name, "arguments": {}}}


def test_unknown_origin_is_refused(gateway_client, received):
    """A web page from another site cannot call MCP."""
    response = gateway_client.post("/mcp/", json={}, headers={"Origin": "https://evil.example"})
    assert response.status_code == 403
    assert received == []


def test_too_many_requests_get_429(gateway_client):
    """One client cannot call MCP without limit."""
    gateway_client.app.state.rate_limiter.max_requests = 1
    assert gateway_client.post("/mcp/", json={}).status_code == 401
    response = gateway_client.post("/mcp/", json={})
    assert response.status_code == 429
    assert "Retry-After" in response.headers


def test_admin_tool_asks_for_the_admin_scope(gateway_client, received, okta_keys):
    """A customer calling an admin tool is told which scope to log in for."""
    headers = {"Authorization": f"Bearer {make_token(okta_keys)}"}
    response = gateway_client.post("/mcp/", json=build_tool_call("admin_restock"), headers=headers)
    assert response.status_code == 403
    assert 'scope="fashion.admin"' in response.headers["WWW-Authenticate"]
    assert received == []


def test_catalog_can_be_public(gateway_client, received, monkeypatch):
    """With login not required, catalog tools work without a token and private tools do not."""
    monkeypatch.setattr(get_gateway_settings(), "mcp_require_login", False)
    assert gateway_client.post("/mcp/", json=build_tool_call("search_products")).status_code == 200
    assert gateway_client.post("/mcp/", json=build_tool_call("view_cart")).status_code == 401
    assert len(received) == 1
