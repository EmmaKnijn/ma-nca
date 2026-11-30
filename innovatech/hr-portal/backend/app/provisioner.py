import logging

import httpx

from app.config import Settings

logger = logging.getLogger(__name__)


class ProvisionerError(RuntimeError):
    """Raised when triggering the workstation provisioning workflow fails."""


class WorkstationProvisionerClient:
    """Triggers GitHub Actions `workflow_dispatch` for employee Fedora KDE workstations."""

    def __init__(self, settings: Settings) -> None:
        self._api_url = settings.github_api_url.rstrip("/")
        self._repo = settings.github_repo
        self._workflow = settings.github_workstation_workflow
        self._ref = settings.github_workstation_ref
        self._token = settings.github_provisioner_token

    @property
    def is_configured(self) -> bool:
        return bool(self._token)

    def dispatch(self, action: str, ipa_uid: str, workstation_hostname: str) -> dict[str, str]:
        if action not in ("provision", "decommission"):
            raise ProvisionerError(f"Unsupported workstation action: {action}")
        if not self._token:
            raise ProvisionerError("GITHUB_PROVISIONER_TOKEN is not configured.")

        url = f"{self._api_url}/repos/{self._repo}/actions/workflows/{self._workflow}/dispatches"
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(
                url,
                headers={
                    "Authorization": f"Bearer {self._token}",
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                },
                json={
                    "ref": self._ref,
                    "inputs": {
                        "action": action,
                        "employee_uid": ipa_uid,
                        "workstation_hostname": workstation_hostname,
                    },
                },
            )
            if resp.status_code != 204:
                raise ProvisionerError(
                    f"GitHub workflow dispatch failed (HTTP {resp.status_code}): {resp.text[:200]}"
                )
        logger.info(
            "Dispatched %s workflow for %s (%s)",
            action,
            ipa_uid,
            workstation_hostname,
        )
        return {
            "workflow": self._workflow,
            "ref": self._ref,
            "action": action,
            "workstation_hostname": workstation_hostname,
        }
