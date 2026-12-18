"""Tests for desktop client login through the gateway."""

from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from gateway.main import create_gateway

CLIENT_REDIRECT = "http://localhost:5000/oauth/callback"
CALLBACK_PATH = "/api/v1/auth/callback"


@pytest.fixture
def sent_to_okta() -> list:
    """Collect the token requests sent to Okta.

    Returns:
        list: The requests.
    """
    return []


@pytest.fixture
def login_client(sent_to_okta: list) -> TestClient:
    """Return a gateway client with a fake Okta token endpoint.

    Args:
        sent_to_okta: List that collects the requests.

    Returns:
        TestClient: The gateway client.
    """

    def answer_token(request: httpx.Request) -> httpx.Response:
        """Record the request and issue a fake token."""
        sent_to_okta.append(parse_qs(request.content.decode()))
        return httpx.Response(200, json={"access_token": "token", "token_type": "Bearer"})

    return TestClient(create_gateway(okta_transport=httpx.MockTransport(answer_token)), follow_redirects=False)


def read_query(response) -> dict:
    """Read the query of a redirect.

    Args:
        response: The redirect response.

    Returns:
        dict: Query values.
    """
    query = parse_qs(urlsplit(response.headers["location"]).query)
    return {name: values[0] for name, values in query.items()}


def test_client_can_register(login_client):
    """A local client gets the Okta client id; a remote address is refused."""
    registered = login_client.post("/oauth/register", json={"redirect_uris": [CLIENT_REDIRECT]})
    assert registered.status_code == 201
    assert registered.json()["client_id"] == "test-client-id"

    for bad_url in ("https://evil.example/cb", "http://localhost@evil.example/cb"):
        refused = login_client.post("/oauth/register", json={"redirect_uris": [bad_url]})
        assert refused.status_code == 400


def test_login_goes_to_okta_and_back_to_the_client(login_client):
    """The code returns to the client's own port with its own state."""
    query = {
        "client_id": "test-client-id",
        "response_type": "code",
        "redirect_uri": CLIENT_REDIRECT,
        "state": "client-state",
        "code_challenge": "challenge",
        "code_challenge_method": "S256",
        "resource": "http://localhost:8000/mcp/",
    }
    to_okta = read_query(login_client.get("/oauth/authorize", params=query))
    assert to_okta["redirect_uri"] == "http://localhost:8000" + CALLBACK_PATH
    assert "offline_access" in to_okta["scope"]
    assert "resource" not in to_okta
    assert to_okta["prompt"] == "login"

    back = login_client.get(CALLBACK_PATH, params={"code": "abc", "state": to_okta["state"]})
    assert back.headers["location"].startswith(CLIENT_REDIRECT)
    assert read_query(back) == {"code": "abc", "state": "client-state", "iss": "http://localhost:8000"}


def test_admin_scope_is_added_when_the_client_asks(login_client):
    """A client can step up to the admin scope, but not ask for other scopes."""
    query = {
        "client_id": "test-client-id",
        "response_type": "code",
        "redirect_uri": CLIENT_REDIRECT,
        "code_challenge": "challenge",
        "code_challenge_method": "S256",
        "scope": "fashion.customer fashion.admin okta.users.manage",
    }
    scopes = read_query(login_client.get("/oauth/authorize", params=query))["scope"].split()
    assert "fashion.admin" in scopes
    assert "offline_access" in scopes
    assert "okta.users.manage" not in scopes


def test_changed_state_is_refused(login_client):
    """Nobody can point the callback somewhere else."""
    response = login_client.get(CALLBACK_PATH, params={"code": "abc", "state": "mcp.forged.value"})
    assert response.status_code == 400


def test_code_exchange_uses_the_registered_redirect(login_client, sent_to_okta):
    """Okta sees the same redirect address as at login, and no secret is added."""
    form = {"grant_type": "authorization_code", "code": "abc", "code_verifier": "v", "redirect_uri": CLIENT_REDIRECT}
    response = login_client.post("/oauth/token", data=form)
    assert response.json()["access_token"] == "token"
    assert sent_to_okta[0]["redirect_uri"] == ["http://localhost:8000" + CALLBACK_PATH]
    assert "client_secret" not in sent_to_okta[0]


def test_other_grant_types_are_refused(login_client, sent_to_okta):
    """Only login and refresh are forwarded."""
    response = login_client.post("/oauth/token", data={"grant_type": "password"})
    assert response.status_code == 400
    assert sent_to_okta == []
