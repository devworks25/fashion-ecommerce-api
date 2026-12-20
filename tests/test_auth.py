"""Tests for Okta PKCE login, token verification and route protection."""

import base64
import hashlib
import json
import time
from urllib.parse import parse_qs, urlparse

import httpx

from app.auth import service
from app.auth.schemas import TokenResponse
from tests.conftest import make_token


def test_code_challenge_is_s256_of_verifier():
    """The challenge must be the base64url SHA-256 of the verifier, without padding."""
    verifier = service.generate_code_verifier()
    expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    assert 43 <= len(verifier) <= 128
    assert service.create_code_challenge(verifier) == expected


def test_login_returns_okta_url_and_sets_pkce_cookie(client):
    """Login gives an Okta authorize URL with S256 challenge and stores the verifier in a cookie."""
    response = client.get("/api/v1/auth/login")
    assert response.status_code == 200
    body = response.json()
    query = parse_qs(urlparse(body["authorization_url"]).query)

    assert body["authorization_url"].startswith("https://test.okta.com/oauth2/default/v1/authorize")
    assert query["code_challenge_method"] == ["S256"]
    assert query["state"] == [body["state"]]

    cookie = json.loads(base64.urlsafe_b64decode(response.cookies["okta_pkce"]))
    assert cookie["state"] == body["state"]
    assert service.create_code_challenge(cookie["code_verifier"]) == query["code_challenge"][0]


def test_callback_rejects_wrong_state(client):
    """A callback whose state does not match the cookie is refused."""
    client.get("/api/v1/auth/login")
    response = client.get("/api/v1/auth/callback", params={"code": "abc", "state": "wrong"})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


def test_callback_exchanges_code_with_verifier(client, okta_keys, monkeypatch):
    """A valid callback sends the code and the stored verifier to Okta."""
    sent = {}
    access_token = make_token(okta_keys)

    def fake_post(url, data, headers, timeout):
        """Pretend to be the Okta token endpoint."""
        sent.update(data)
        return httpx.Response(200, json={"access_token": access_token, "token_type": "Bearer", "expires_in": 3600})

    monkeypatch.setattr(service.httpx, "post", fake_post)
    login = client.get("/api/v1/auth/login").json()
    cookie = json.loads(base64.urlsafe_b64decode(client.cookies["okta_pkce"]))

    response = client.get("/api/v1/auth/callback", params={"code": "auth-code", "state": login["state"]})
    assert response.status_code == 200
    assert response.json()["access_token"] == access_token
    assert sent["code"] == "auth-code"
    assert sent["code_verifier"] == cookie["code_verifier"]
    assert sent["grant_type"] == "authorization_code"


def test_protected_route_needs_token(client):
    """Cart, profile and checkout routes return 401 without a token."""
    assert client.get("/api/v1/cart").status_code == 401
    assert client.post("/api/v1/orders/checkout", json={}).status_code == 401


def test_valid_okta_token_is_accepted(client, okta_keys):
    """A correctly signed token gives access and maps uid to customer_id."""
    token = make_token(okta_keys)
    response = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.json()["customer_id"] == "okta-user-1"
    assert response.json()["email"] == "riya@example.com"


def test_expired_token_is_rejected(client, okta_keys):
    """An expired token returns 401."""
    token = make_token(okta_keys, exp=int(time.time()) - 60)
    response = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


def test_wrong_audience_is_rejected(client, okta_keys):
    """A token issued for another API returns 401."""
    token = make_token(okta_keys, aud="api://other")
    response = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


def bearer(token: str) -> dict:
    """Build the Authorization header for a token.

    Args:
        token: The access token.

    Returns:
        dict: The header.
    """
    return {"Authorization": f"Bearer {token}"}


def test_customer_routes_need_customer_scope(client, okta_keys):
    """A valid token without fashion.customer gets 403 insufficient_scope."""
    token = make_token(okta_keys, scp=["openid", "profile", "email"])
    response = client.get("/api/v1/cart", headers=bearer(token))
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "insufficient_scope"
    assert response.json()["error"]["details"]["required_scope"] == "fashion.customer"
    assert 'error="insufficient_scope"' in response.headers["WWW-Authenticate"]

    assert client.get("/api/v1/auth/me", headers=bearer(token)).status_code == 200
    assert client.get("/api/v1/cart", headers=bearer(make_token(okta_keys))).status_code == 200


def test_admin_route_needs_admin_scope_and_group(client, okta_keys):
    """Admin routes need both the fashion.admin scope and the admin group."""
    payload = {"name": "Women"}
    admin_scopes = ["openid", "fashion.customer", "fashion.admin"]

    customer_token = make_token(okta_keys)
    response = client.post("/api/v1/categories", json=payload, headers=bearer(customer_token))
    assert response.json()["error"]["code"] == "insufficient_scope"

    group_without_scope = make_token(okta_keys, groups=["FashionStoreAdmins"])
    response = client.post("/api/v1/categories", json=payload, headers=bearer(group_without_scope))
    assert response.status_code == 403
    assert response.json()["error"]["details"]["required_scope"] == "fashion.admin"

    scope_without_group = make_token(okta_keys, scp=admin_scopes)
    response = client.post("/api/v1/categories", json=payload, headers=bearer(scope_without_group))
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"

    real_admin = make_token(okta_keys, scp=admin_scopes, groups=["FashionStoreAdmins"])
    response = client.post("/api/v1/categories", json=payload, headers=bearer(real_admin))
    assert response.status_code == 201


def test_login_asks_for_admin_scope_only_when_requested(client):
    """The admin login link adds fashion.admin; the normal one does not."""
    normal = parse_qs(urlparse(client.get("/api/v1/auth/login").json()["authorization_url"]).query)
    admin = parse_qs(urlparse(client.get("/api/v1/auth/login?admin=true").json()["authorization_url"]).query)
    assert "fashion.customer" in normal["scope"][0].split()
    assert "fashion.admin" not in normal["scope"][0].split()
    assert "fashion.admin" in admin["scope"][0].split()


def fake_okta_tokens(monkeypatch, access_token: str, id_token: str | None = None) -> None:
    """Make the Okta token endpoint answer with the given tokens.

    Args:
        monkeypatch: Pytest monkeypatch fixture.
        access_token: Access token Okta should return.
        id_token: ID token Okta should return.
    """
    body = {"access_token": access_token, "token_type": "Bearer", "expires_in": 3600}
    if id_token:
        body["id_token"] = id_token

    def fake_post(url, data, headers, timeout):
        """Pretend to be the Okta token endpoint."""
        return httpx.Response(200, json=body)

    monkeypatch.setattr(service.httpx, "post", fake_post)


def test_first_login_creates_profile(client, okta_keys, monkeypatch):
    """The first login creates the profile from the ID token and returns it."""
    id_token = make_token(okta_keys, aud="test-client-id", given_name="Riya", family_name="Sharma", email="riya@example.com")
    fake_okta_tokens(monkeypatch, make_token(okta_keys), id_token)
    login = client.get("/api/v1/auth/login").json()

    response = client.get("/api/v1/auth/callback", params={"code": "auth-code", "state": login["state"]})
    body = response.json()
    assert response.status_code == 200
    assert body["customer_id"] == "okta-user-1"
    assert body["profile_created"] is True
    assert body["customer"]["first_name"] == "Riya"
    assert body["customer"]["last_name"] == "Sharma"
    assert body["customer"]["email"] == "riya@example.com"

    profile = client.get("/api/v1/customers/me", headers=bearer(make_token(okta_keys)))
    assert profile.status_code == 200
    assert profile.json()["first_name"] == "Riya"


def test_next_login_returns_existing_profile(client, okta_keys, monkeypatch):
    """A second login returns the saved profile and does not create a new one."""
    id_token = make_token(okta_keys, aud="test-client-id", given_name="Riya", family_name="Sharma")
    fake_okta_tokens(monkeypatch, make_token(okta_keys), id_token)

    first = client.post("/api/v1/auth/token", json={"code": "code-1", "code_verifier": "v" * 43})
    second = client.post("/api/v1/auth/token", json={"code": "code-2", "code_verifier": "v" * 43})
    assert first.json()["profile_created"] is True
    assert second.json()["profile_created"] is False
    assert second.json()["customer"]["created_at"] == first.json()["customer"]["created_at"]


def test_login_without_customer_scope_has_no_profile(client, okta_keys, monkeypatch):
    """Without the customer scope the tokens come back but no profile is made."""
    fake_okta_tokens(monkeypatch, make_token(okta_keys, scp=["openid", "profile", "email"]))

    response = client.post("/api/v1/auth/token", json={"code": "code-1", "code_verifier": "v" * 43})
    assert response.status_code == 200
    assert response.json()["customer"] is None
    assert response.json()["profile_created"] is False


def test_logout_revokes_tokens_and_returns_logout_url(client, okta_keys, monkeypatch):
    """Logout revokes the refresh and access tokens and gives the Okta logout URL."""
    revoked = []

    def fake_post(url, data, headers, timeout):
        """Pretend to be the Okta revoke endpoint."""
        revoked.append((url, data["token_type_hint"], data["token"]))
        return httpx.Response(200)

    monkeypatch.setattr(service.httpx, "post", fake_post)
    access_token = make_token(okta_keys)
    body = {"refresh_token": "refresh-1", "id_token": "id-1"}

    response = client.post("/api/v1/auth/logout", json=body, headers=bearer(access_token))
    assert response.status_code == 200
    assert response.json()["revoked"] == ["refresh_token", "access_token"]
    assert response.json()["logout_url"].startswith("https://test.okta.com/oauth2/default/v1/logout?id_token_hint=id-1")
    assert revoked[0] == ("https://test.okta.com/oauth2/default/v1/revoke", "refresh_token", "refresh-1")
    assert revoked[1] == ("https://test.okta.com/oauth2/default/v1/revoke", "access_token", access_token)


def test_logout_needs_token(client):
    """Logout without an access token returns 401."""
    response = client.post("/api/v1/auth/logout", json={})
    assert response.status_code == 401


def test_login_returns_the_code_verifier(client):
    """The returned verifier matches the challenge sent to Okta."""
    body = client.get("/api/v1/auth/login").json()
    query = parse_qs(urlparse(body["authorization_url"]).query)
    assert service.create_code_challenge(body["code_verifier"]) == query["code_challenge"][0]


def test_callback_works_without_the_cookie(client, okta_keys, monkeypatch):
    """A login started elsewhere, for example in Postman, finishes once in the browser."""
    body = client.get("/api/v1/auth/login").json()
    used_verifiers = []

    def fake_exchange(code: str, code_verifier: str) -> TokenResponse:
        """Record the verifier and return tokens without calling Okta."""
        used_verifiers.append(code_verifier)
        return TokenResponse(access_token=make_token(okta_keys), expires_in=3600)

    monkeypatch.setattr(service, "exchange_code_for_tokens", fake_exchange)
    client.cookies.clear()
    params = {"code": "abc", "state": body["state"]}

    assert client.get("/api/v1/auth/callback", params=params).status_code == 200
    assert used_verifiers == [body["code_verifier"]]
    assert client.get("/api/v1/auth/callback", params=params).status_code == 401


def test_admin_login_has_its_own_callback_and_admin_scope(client):
    response = client.get("/api/v1/admin/login", follow_redirects=False)

    assert response.status_code == 307
    query = parse_qs(urlparse(response.headers["location"]).query)
    assert query["redirect_uri"] == ["http://localhost:8000/api/v1/admin/callback"]
    assert query["prompt"] == ["login"]
    assert {"fashion.customer", "fashion.admin"} <= set(query["scope"][0].split())


def test_admin_callback_refuses_a_customer(client, okta_keys, monkeypatch):
    fake_okta_tokens(monkeypatch, make_token(okta_keys), make_token(okta_keys, aud="test-client-id"))
    state = client.get("/api/v1/admin/login?redirect=false").json()["state"]

    response = client.get("/api/v1/admin/callback", params={"code": "auth-code", "state": state})

    assert response.status_code == 403
    assert "access_token" not in response.text
