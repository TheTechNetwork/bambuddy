"""Cloudflare Access sign-in for the MCP endpoint.

Behind an Access application with Managed OAuth, the client signs in to Access
and Bambuddy gets the user's Access JWT in ``Cf-Access-Jwt-Assertion``. The
JWT must be signed by the team's key for the configured AUD, and its email must
belong to an active Bambuddy user; the tools then act as that user.
"""

from __future__ import annotations

import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from httpx import AsyncClient
from sqlalchemy import select

from backend.app.core.auth import generate_api_key, get_password_hash
from backend.app.mcp_server import cf_access
from backend.app.models.api_key import APIKey
from backend.app.models.printer import Printer
from backend.app.models.settings import Settings
from backend.app.models.user import User

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

TEAM = "team.cloudflareaccess.com"
ISSUER = f"https://{TEAM}"
AUD = "a" * 64
MCP_HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
    "MCP-Protocol-Version": "2025-11-25",
}

_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class _FakeJWKClient:
    """Stands in for the team's published certs: the one key Access signs with."""

    def get_signing_key_from_jwt(self, token):
        return jwt.PyJWK.from_dict(
            {**jwt.algorithms.RSAAlgorithm.to_jwk(_KEY.public_key(), as_dict=True), "kid": "k1", "alg": "RS256"}
        )


def _token(*, email="eli@example.com", aud=AUD, iss=ISSUER, key=_KEY, exp_in=300, alg="RS256", **extra) -> str:
    now = int(time.time())
    claims = {"aud": [aud], "iss": iss, "iat": now, "exp": now + exp_in, "sub": "user-id", **extra}
    if email is not None:
        claims["email"] = email
    return jwt.encode(claims, key, algorithm=alg, headers={"kid": "k1"})


async def _set(db_session, key: str, value: str) -> None:
    row = await db_session.scalar(select(Settings).where(Settings.key == key))
    if row is None:
        db_session.add(Settings(key=key, value=value))
    else:
        row.value = value
    await db_session.commit()


async def _rpc(client: AsyncClient, method: str, params: dict | None = None, headers: dict | None = None):
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    return await client.post("/mcp", json=body, headers={**MCP_HEADERS, **(headers or {})})


def _access(token: str) -> dict[str, str]:
    # Access also hands the client an opaque OAuth token, which it sends on.
    return {"Cf-Access-Jwt-Assertion": token, "Authorization": "Bearer opaque-access-oauth-token"}


@pytest.fixture
async def access_on(db_session, monkeypatch):
    monkeypatch.setenv(cf_access.TEAM_DOMAIN_ENV, TEAM)
    monkeypatch.setenv(cf_access.AUD_ENV, f"other-aud,{AUD}")
    monkeypatch.setattr(cf_access, "_client", lambda url: _FakeJWKClient())
    await _set(db_session, "auth_enabled", "true")
    await _set(db_session, "mcp_enabled", "true")


@pytest.fixture
async def eli(db_session):
    user = User(username="eli", email="Eli@Example.com", password_hash=get_password_hash("password"), role="admin")
    db_session.add(user)
    await db_session.commit()
    return user


@pytest.fixture
async def printer(db_session):
    printer = Printer(name="X1C", ip_address="192.0.2.20", serial_number="00M00A0000000020", access_code="12345678")
    db_session.add(printer)
    await db_session.commit()
    return printer


class TestConfig:
    async def test_off_without_both_settings(self, monkeypatch):
        monkeypatch.delenv(cf_access.TEAM_DOMAIN_ENV, raising=False)
        monkeypatch.setenv(cf_access.AUD_ENV, AUD)
        assert cf_access.config() is None
        monkeypatch.setenv(cf_access.TEAM_DOMAIN_ENV, TEAM)
        monkeypatch.delenv(cf_access.AUD_ENV)
        assert cf_access.config() is None

    async def test_a_url_is_reduced_to_its_host(self, monkeypatch):
        monkeypatch.setenv(cf_access.TEAM_DOMAIN_ENV, f"https://{TEAM}/")
        monkeypatch.setenv(cf_access.AUD_ENV, AUD)
        cfg = cf_access.config()
        assert cfg.issuer == ISSUER
        assert cfg.certs_url == f"{ISSUER}/cdn-cgi/access/certs"

    async def test_a_path_is_refused(self, monkeypatch):
        monkeypatch.setenv(cf_access.TEAM_DOMAIN_ENV, f"{TEAM}/evil")
        monkeypatch.setenv(cf_access.AUD_ENV, AUD)
        assert cf_access.config() is None


class TestSignIn:
    async def test_an_access_user_gets_the_tools(self, async_client, access_on, eli):
        response = await _rpc(async_client, "tools/list", headers=_access(_token()))
        assert response.status_code == 200, response.text
        tools = {tool["name"] for tool in response.json()["result"]["tools"]}
        assert {"printer_overview", "stop_print", "add_to_queue"} <= tools

    async def test_calls_run_as_that_user(self, async_client, access_on, eli, printer):
        body = {"name": "list_printers", "arguments": {}}
        response = await _rpc(async_client, "tools/call", body, headers=_access(_token()))
        assert response.status_code == 200, response.text
        result = response.json()["result"]
        assert result.get("isError") is not True, result
        assert "X1C" in result["content"][0]["text"]

    async def test_ignored_while_access_is_not_configured(self, async_client, db_session, eli, monkeypatch):
        monkeypatch.delenv(cf_access.TEAM_DOMAIN_ENV, raising=False)
        await _set(db_session, "auth_enabled", "true")
        await _set(db_session, "mcp_enabled", "true")
        response = await _rpc(async_client, "tools/list", headers=_access(_token()))
        assert response.status_code == 401
        assert "API key required" in response.text

    async def test_still_needs_auth_enabled(self, async_client, db_session, access_on, eli):
        from backend.app.core.auth import invalidate_auth_enabled_cache

        await _set(db_session, "auth_enabled", "false")
        invalidate_auth_enabled_cache()
        assert (await _rpc(async_client, "tools/list", headers=_access(_token()))).status_code == 403

    async def test_an_api_key_still_takes_precedence(self, async_client, db_session, access_on, eli):
        full_key, key_hash, key_prefix = generate_api_key()
        db_session.add(APIKey(name="ro", key_hash=key_hash, key_prefix=key_prefix, can_read_status=True))
        await db_session.commit()
        headers = {"X-API-Key": full_key, "Cf-Access-Jwt-Assertion": _token()}
        tools = {t["name"] for t in (await _rpc(async_client, "tools/list", headers=headers)).json()["result"]["tools"]}
        assert "printer_overview" in tools
        assert "stop_print" not in tools  # the read-only key's view, not the admin's


class TestRefused:
    @pytest.mark.parametrize(
        "token",
        [
            pytest.param(lambda: _token(key=_OTHER_KEY), id="wrong-signature"),
            pytest.param(lambda: _token(aud="b" * 64), id="wrong-aud"),
            pytest.param(lambda: _token(iss="https://evil.cloudflareaccess.com"), id="wrong-issuer"),
            pytest.param(lambda: _token(exp_in=-120), id="expired"),
            pytest.param(lambda: _token(email=None, common_name="service-token"), id="service-token"),
            pytest.param(lambda: "not.a.jwt", id="garbage"),
        ],
    )
    async def test_bad_tokens_are_401(self, async_client, access_on, eli, token):
        response = await _rpc(async_client, "tools/list", headers=_access(token()))
        assert response.status_code == 401, response.text

    async def test_hs256_signed_with_the_public_key_is_refused(self, async_client, access_on, eli):
        """Algorithm confusion: only RS256 is accepted."""
        now = int(time.time())
        claims = {"aud": [AUD], "iss": ISSUER, "iat": now, "exp": now + 300, "email": "eli@example.com"}
        forged = jwt.encode(claims, "s" * 32, algorithm="HS256", headers={"kid": "k1"})
        assert (await _rpc(async_client, "tools/list", headers=_access(forged))).status_code == 401

    async def test_an_unknown_email_is_403(self, async_client, access_on, eli):
        response = await _rpc(async_client, "tools/list", headers=_access(_token(email="someone@example.com")))
        assert response.status_code == 403

    async def test_a_disabled_user_is_403(self, async_client, db_session, access_on, eli):
        eli.is_active = False
        await db_session.commit()
        assert (await _rpc(async_client, "tools/list", headers=_access(_token()))).status_code == 403

    async def test_a_user_without_permissions_sees_no_tools(self, async_client, db_session, access_on):
        db_session.add(User(username="guest", email="guest@example.com", password_hash=get_password_hash("x")))
        await db_session.commit()
        response = await _rpc(async_client, "tools/list", headers=_access(_token(email="guest@example.com")))
        assert response.status_code == 200
        assert response.json()["result"]["tools"] == []
