from functools import lru_cache
from typing import List

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "Innovatech HR Portal API"
    log_level: str = "INFO"

    # Database (dedicated Postgres StatefulSet in namespace `hr-portal`)
    database_url: str = Field(
        default="postgresql+psycopg://hr_portal:changeme@hr-portal-postgres:5432/hr_portal"
    )

    # FreeIPA JSON-RPC (HTTPS only, CA-verified — never insecure)
    freeipa_servers: str = Field(
        default="ehv2-prod-ipa-0001.ipa.innovatech.internal,ehv2-prod-ipa-0002.ipa.innovatech.internal"
    )
    freeipa_domain: str = "ipa.innovatech.internal"
    freeipa_username: str = "svc-portal"
    freeipa_password: str = ""
    freeipa_ca_cert: str = "/etc/ipa/ca.crt"
    freeipa_timeout_seconds: float = 10.0

    # Keycloak OIDC verification & Admin API session revocation
    keycloak_internal_url: str = "http://keycloak.identity.svc.cluster.local:8080"
    keycloak_public_issuer: str = "https://keycloak.innovatech.arpa/realms/innovatech"
    keycloak_realm: str = "innovatech"
    keycloak_audience: str = "hr-portal-backend"
    keycloak_admin_client_id: str = "portal-backend-admin"
    keycloak_admin_client_secret: str = ""
    keycloak_timeout_seconds: float = 10.0

    # GitHub Actions workstation provisioning workflow dispatch
    github_api_url: str = "https://api.github.com"
    github_repo: str = "EmmaKnijn/ma-nca"
    github_workstation_workflow: str = "workstation-provisioning.yml"
    github_workstation_ref: str = "main"
    github_provisioner_token: str = ""

    # CORS origins (comma-separated)
    cors_origins: str = "https://hr.innovatech.arpa,http://hr.innovatech.arpa,http://localhost:5173"

    @property
    def freeipa_server_list(self) -> List[str]:
        return [s.strip() for s in self.freeipa_servers.split(",") if s.strip()]

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def keycloak_jwks_url(self) -> str:
        base = self.keycloak_internal_url.rstrip("/")
        return f"{base}/realms/{self.keycloak_realm}/protocol/openid-connect/certs"


@lru_cache
def get_settings() -> Settings:
    return Settings()
