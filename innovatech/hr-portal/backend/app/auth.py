import logging
from dataclasses import dataclass
from typing import Optional

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)

bearer_scheme = HTTPBearer(auto_error=False)

READER_GROUPS = frozenset({"hr-staff", "hr-admin", "it-admin"})
WRITER_GROUPS = frozenset({"hr-staff", "hr-admin"})
ADMIN_GROUPS = frozenset({"hr-admin", "it-admin"})


@dataclass(frozen=True)
class Actor:
    sub: str
    username: str
    email: Optional[str]
    groups: tuple[str, ...]

    @property
    def can_write(self) -> bool:
        return bool(set(self.groups) & WRITER_GROUPS)

    @property
    def is_admin(self) -> bool:
        return bool(set(self.groups) & ADMIN_GROUPS)


_jwks_clients: dict[str, PyJWKClient] = {}


def _get_jwks_client(jwks_url: str) -> PyJWKClient:
    client = _jwks_clients.get(jwks_url)
    if client is None:
        client = PyJWKClient(jwks_url, cache_keys=True, lifespan=300)
        _jwks_clients[jwks_url] = client
    return client


def verify_access_token(token: str, settings: Settings) -> Actor:
    try:
        jwk_client = _get_jwks_client(settings.keycloak_jwks_url)
        signing_key = jwk_client.get_signing_key_from_jwt(token)
        payload = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256", "RS384", "RS512", "ES256"],
            audience=settings.keycloak_audience,
            issuer=settings.keycloak_public_issuer,
            options={"require": ["exp", "iat", "sub"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Access token has expired.",
        ) from exc
    except jwt.InvalidTokenError as exc:
        logger.warning("Rejected invalid JWT: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid access token.",
        ) from exc
    except Exception as exc:
        logger.error("Failed to verify JWT against Keycloak JWKS: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Identity provider verification unavailable.",
        ) from exc

    raw_groups = payload.get("groups") or []
    if not isinstance(raw_groups, list):
        raw_groups = []
    # Normalize optional leading slashes if full-path mapper was ever toggled
    normalized_groups = tuple(str(g).lstrip("/") for g in raw_groups if g)
    username = str(payload.get("preferred_username") or payload.get("sub"))
    email = payload.get("email")

    return Actor(
        sub=str(payload["sub"]),
        username=username,
        email=str(email) if email else None,
        groups=normalized_groups,
    )


def get_current_actor(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    settings: Settings = Depends(get_settings),
) -> Actor:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Bearer access token.",
        )
    return verify_access_token(credentials.credentials, settings)


def require_portal_reader(actor: Actor = Depends(get_current_actor)) -> Actor:
    if not (set(actor.groups) & READER_GROUPS):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access requires membership in hr-staff, hr-admin, or it-admin.",
        )
    return actor


def require_hr_writer(actor: Actor = Depends(get_current_actor)) -> Actor:
    if not (set(actor.groups) & WRITER_GROUPS):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Action requires membership in hr-staff or hr-admin.",
        )
    return actor
