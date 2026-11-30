import logging

import httpx

from app.config import Settings

logger = logging.getLogger(__name__)


class KeycloakAdminError(RuntimeError):
    """Raised when Keycloak session revocation fails."""


class KeycloakAdminClient:
    """Minimal Keycloak Admin API client (`portal-backend-admin`) for offboarding
    session revocation (Check 1 in innovatech/docs/keycloak-ldap-federation.md).
    """

    def __init__(self, settings: Settings) -> None:
        self._base_url = settings.keycloak_internal_url.rstrip("/")
        self._realm = settings.keycloak_realm
        self._client_id = settings.keycloak_admin_client_id
        self._client_secret = settings.keycloak_admin_client_secret
        self._timeout = settings.keycloak_timeout_seconds

    def revoke_user_sessions(self, username: str) -> bool:
        """Terminate all active Keycloak SSO sessions for `username`.

        Returns True if the user existed in Keycloak and sessions were revoked,
        or False if the user has never logged into Keycloak yet.
        """
        if not self._client_secret:
            raise KeycloakAdminError("KEYCLOAK_ADMIN_CLIENT_SECRET is not configured.")

        with httpx.Client(timeout=self._timeout) as client:
            token_resp = client.post(
                f"{self._base_url}/realms/{self._realm}/protocol/openid-connect/token",
                data={
                    "grant_type": "client_credentials",
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                },
            )
            if token_resp.status_code != 200:
                raise KeycloakAdminError(
                    f"Failed to obtain portal-backend-admin token (HTTP {token_resp.status_code})."
                )
            access_token = token_resp.json()["access_token"]
            headers = {"Authorization": f"Bearer {access_token}"}

            users_resp = client.get(
                f"{self._base_url}/admin/realms/{self._realm}/users",
                headers=headers,
                params={"username": username, "exact": "true"},
            )
            users_resp.raise_for_status()
            users = users_resp.json()
            if not users:
                logger.info("User %s not imported in Keycloak; no active sessions to revoke.", username)
                return False

            user_id = users[0]["id"]
            logout_resp = client.post(
                f"{self._base_url}/admin/realms/{self._realm}/users/{user_id}/logout",
                headers=headers,
            )
            if logout_resp.status_code not in (200, 204):
                raise KeycloakAdminError(
                    f"Keycloak logout failed for {username} (HTTP {logout_resp.status_code})."
                )
            return True
