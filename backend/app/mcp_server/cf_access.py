"""Cloudflare Access sign-in for the MCP endpoint.

When Bambuddy sits behind a Cloudflare Access application with Managed OAuth,
an MCP client signs in to Access, not to Bambuddy, and every request reaches
Bambuddy with the user's Access JWT in the ``Cf-Access-Jwt-Assertion`` header.
This module checks that JWT and finds the Bambuddy user it names.

It is off unless both environment variables are set:

``CF_ACCESS_TEAM_DOMAIN``
    The Zero Trust team domain, such as ``myteam.cloudflareaccess.com``. The
    JWT must be issued by ``https://<team domain>`` and signed by one of the
    keys published at ``https://<team domain>/cdn-cgi/access/certs``.
``CF_ACCESS_AUD``
    The Access application's AUD tag. Several may be given, comma-separated.

These are deployment settings rather than UI settings on purpose: someone
holding an admin session cannot point Bambuddy at an identity provider of
their own.

The JWT is checked for its signature (RS256 only), issuer, audience and
expiry. Its ``email`` claim must match an active Bambuddy user's email, case
insensitively; a service-token JWT has no email and is refused. Access does
the sign-in (and any MFA its policy asks for), so the Bambuddy password and
Bambuddy 2FA are not asked again on this path.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass

import anyio
import jwt
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.app.models.user import User

logger = logging.getLogger(__name__)

HEADER = "cf-access-jwt-assertion"
TEAM_DOMAIN_ENV = "CF_ACCESS_TEAM_DOMAIN"
AUD_ENV = "CF_ACCESS_AUD"

# Access rotates its signing keys every six weeks and publishes the next key
# ahead of time; an hour's cache is well inside that, and an unknown kid
# triggers a refetch anyway.
_JWKS_LIFESPAN = 3600
# Clock skew allowed on exp, nbf and iat.
_LEEWAY = 30
_FETCH_TIMEOUT = 10


@dataclass(frozen=True)
class AccessConfig:
    issuer: str
    audiences: tuple[str, ...]

    @property
    def certs_url(self) -> str:
        return f"{self.issuer}/cdn-cgi/access/certs"


def config() -> AccessConfig | None:
    """The configured Access application, or None when the feature is off."""
    domain = os.environ.get(TEAM_DOMAIN_ENV, "").strip().lower()
    audiences = tuple(a.strip() for a in os.environ.get(AUD_ENV, "").split(",") if a.strip())
    if not domain or not audiences:
        return None
    domain = domain.removeprefix("https://").removeprefix("http://").rstrip("/")
    if not domain or "/" in domain:
        logger.error("%s must be a bare host name such as myteam.cloudflareaccess.com", TEAM_DOMAIN_ENV)
        return None
    return AccessConfig(issuer=f"https://{domain}", audiences=audiences)


_clients: dict[str, jwt.PyJWKClient] = {}


def _client(url: str) -> jwt.PyJWKClient:
    client = _clients.get(url)
    if client is None:
        client = jwt.PyJWKClient(url, cache_jwk_set=True, lifespan=_JWKS_LIFESPAN, timeout=_FETCH_TIMEOUT)
        _clients[url] = client
    return client


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status_code=401, detail=detail, headers={"WWW-Authenticate": "Bearer"})


def _decode(token: str, cfg: AccessConfig) -> dict:
    # PyJWKClient fetches over blocking urllib, so this runs in a worker thread.
    key = _client(cfg.certs_url).get_signing_key_from_jwt(token)
    return jwt.decode(
        token,
        key.key,
        algorithms=["RS256"],
        audience=list(cfg.audiences),
        issuer=cfg.issuer,
        leeway=_LEEWAY,
        options={"require": ["exp", "iat", "iss", "aud"]},
    )


async def verified_email(token: str, cfg: AccessConfig) -> str:
    """The email in a valid Access JWT. Raises 401 for any other token, 503 if the keys cannot be fetched."""
    try:
        claims = await anyio.to_thread.run_sync(_decode, token, cfg)
    except jwt.PyJWKClientConnectionError as exc:
        logger.error("Cloudflare Access keys could not be fetched from %s: %s", cfg.certs_url, exc)
        raise HTTPException(status_code=503, detail="Service temporarily unavailable") from exc
    except jwt.PyJWTError as exc:
        # PyJWKClientError (no key for this kid) is a PyJWTError too.
        logger.warning("Cloudflare Access JWT refused: %s", exc)
        raise _unauthorized("Invalid Cloudflare Access token") from exc
    email = claims.get("email")
    if not isinstance(email, str) or "@" not in email:
        # A service token's JWT names no user.
        raise _unauthorized("The Cloudflare Access token does not name a user")
    return email.strip().lower()


async def user_for_email(db: AsyncSession, email: str) -> User:
    """The active Bambuddy user with this email, with groups loaded for permission checks."""
    result = await db.execute(select(User).where(func.lower(User.email) == email).options(selectinload(User.groups)))
    users = result.scalars().all()
    if len(users) != 1:
        # None, or an ambiguous match: refuse rather than guess who this is.
        logger.warning("Cloudflare Access sign-in for %s matched %d Bambuddy users", email, len(users))
        raise HTTPException(status_code=403, detail="No Bambuddy user has this email")
    user = users[0]
    if not user.is_active:
        raise HTTPException(status_code=403, detail="User account is disabled")
    return user
