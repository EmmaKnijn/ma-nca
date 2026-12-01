from datetime import datetime, timedelta, timezone
import logging
import re
import secrets
import string
from typing import Any

import httpx

from app.config import Settings

logger = logging.getLogger(__name__)

ROLE_GROUP_RE = re.compile(r"^role-[a-z0-9][a-z0-9-]{0,30}$")


class FreeIPAError(RuntimeError):
    """Raised when a FreeIPA JSON-RPC call fails."""


def generate_temp_password(length: int = 20) -> str:
    """Generate a CSPRNG initial password satisfying FreeIPA policy (>=12 chars, >=3 classes).

    create_user() sets krbpasswordexpiration to +90 days (matching global_policy) so
    employees can log straight into their Fedora KDE workstations without hitting
    the FreeIPA/krb5 expired-password kadmin/changepw issue.
    """
    if length < 16:
        length = 16
    lower = string.ascii_lowercase
    upper = string.ascii_uppercase
    digits = string.digits
    symbols = "!@#$%^&*-_=+"
    all_chars = lower + upper + digits + symbols

    chars = [
        secrets.choice(lower),
        secrets.choice(upper),
        secrets.choice(digits),
        secrets.choice(symbols),
    ] + [secrets.choice(all_chars) for _ in range(length - 4)]

    # Fisher-Yates shuffle with CSPRNG
    for i in range(len(chars) - 1, 0, -1):
        j = secrets.randbelow(i + 1)
        chars[i], chars[j] = chars[j], chars[i]
    return "".join(chars)


def validate_managed_group(group_name: str) -> None:
    """Defence-in-depth mirror of svc-portal RBAC: only employees & role-* groups."""
    if group_name == "employees" or ROLE_GROUP_RE.match(group_name):
        return
    raise FreeIPAError(
        f"Group '{group_name}' is outside svc-portal scope (only 'employees' and 'role-*' are permitted)."
    )


class FreeIPAClient:
    """HTTPS-only, CA-verified FreeIPA JSON-RPC client with primary/replica HA failover."""

    def __init__(self, settings: Settings) -> None:
        self._servers = settings.freeipa_server_list
        self._username = settings.freeipa_username
        self._password = settings.freeipa_password
        self._ca_cert = settings.freeipa_ca_cert
        self._timeout = settings.freeipa_timeout_seconds

    def _call(self, method: str, args: list[Any], options: dict[str, Any] | None = None) -> dict[str, Any]:
        if not self._servers:
            raise FreeIPAError("No FreeIPA servers configured.")
        if not self._password:
            raise FreeIPAError("FREEIPA_PASSWORD is not configured for svc-portal.")

        last_exc: Exception | None = None
        for server in self._servers:
            base_url = f"https://{server}"
            referer = f"{base_url}/ipa"
            try:
                # Never disable TLS verification (NFR-02). Always verify against FreeIPA CA.
                with httpx.Client(verify=self._ca_cert, timeout=self._timeout) as client:
                    login_resp = client.post(
                        f"{base_url}/ipa/session/login_password",
                        headers={
                            "Referer": referer,
                            "Content-Type": "application/x-www-form-urlencoded",
                        },
                        data={
                            "user": self._username,
                            "password": self._password,
                        },
                    )
                    if login_resp.status_code != 200:
                        raise FreeIPAError(
                            f"FreeIPA login_password failed on {server} (HTTP {login_resp.status_code})."
                        )

                    rpc_resp = client.post(
                        f"{base_url}/ipa/session/json",
                        headers={
                            "Referer": referer,
                            "Content-Type": "application/json",
                            "Accept": "application/json",
                        },
                        json={
                            "method": method,
                            "params": [args, {**(options or {}), "version": "2.251"}],
                            "id": 0,
                        },
                    )
                    rpc_resp.raise_for_status()
                    payload = rpc_resp.json()
                    if payload.get("error"):
                        err = payload["error"]
                        raise FreeIPAError(
                            f"FreeIPA {method} error ({err.get('code')}): {err.get('message')}"
                        )
                    return payload.get("result") or {}
            except (httpx.ConnectError, httpx.TimeoutException, httpx.NetworkError) as exc:
                logger.warning("FreeIPA server %s unreachable (%s); failing over.", server, exc)
                last_exc = exc
                continue
            except FreeIPAError:
                raise
            except Exception as exc:
                last_exc = exc
                logger.warning("FreeIPA call %s on %s failed: %s", method, server, exc)
                continue

        raise FreeIPAError(f"All FreeIPA servers failed for {method}: {last_exc}")

    def create_user(
        self,
        uid: str,
        first_name: str,
        last_name: str,
        email: str,
        job_title: str,
        temp_password: str,
    ) -> dict[str, Any]:
        expiration = (datetime.now(timezone.utc) + timedelta(days=90)).strftime("%Y%m%d%H%M%SZ")
        opts: dict[str, Any] = {
            "givenname": first_name,
            "sn": last_name,
            "mail": email,
            "userpassword": temp_password,
            "setattr": [f"krbpasswordexpiration={expiration}"],
        }
        if job_title:
            opts["title"] = job_title
        return self._call("user_add", [uid], opts)

    def update_user(
        self,
        uid: str,
        first_name: str | None = None,
        last_name: str | None = None,
        email: str | None = None,
        job_title: str | None = None,
    ) -> dict[str, Any]:
        opts: dict[str, Any] = {}
        if first_name is not None:
            opts["givenname"] = first_name
        if last_name is not None:
            opts["sn"] = last_name
        if email is not None:
            opts["mail"] = email
        if job_title is not None:
            opts["title"] = job_title
        if not opts:
            return {}
        return self._call("user_mod", [uid], opts)

    def add_user_to_group(self, uid: str, group_name: str) -> dict[str, Any]:
        validate_managed_group(group_name)
        res = self._call("group_add_member", [group_name], {"user": [uid]})
        failed = (res.get("failed") or {}).get("member", {}).get("user") or []
        if failed:
            raise FreeIPAError(f"Failed to add {uid} to {group_name}: {failed}")
        return res

    def remove_user_from_group(self, uid: str, group_name: str) -> dict[str, Any]:
        validate_managed_group(group_name)
        res = self._call("group_remove_member", [group_name], {"user": [uid]})
        failed = (res.get("failed") or {}).get("member", {}).get("user") or []
        if failed:
            raise FreeIPAError(f"Failed to remove {uid} from {group_name}: {failed}")
        return res

    def disable_user(self, uid: str) -> dict[str, Any]:
        return self._call("user_disable", [uid], {})

    def get_user(self, uid: str) -> dict[str, Any]:
        return self._call("user_show", [uid], {})

    def list_role_groups(self) -> list[dict[str, str]]:
        result = self._call("group_find", [], {"sizelimit": 0})
        entries = result.get("result") or []
        roles: list[dict[str, str]] = []
        for entry in entries:
            cn_list = entry.get("cn") or []
            if not cn_list:
                continue
            cn = str(cn_list[0])
            if ROLE_GROUP_RE.match(cn):
                desc_list = entry.get("description") or [""]
                roles.append({"name": cn, "description": str(desc_list[0])})
        roles.sort(key=lambda r: r["name"])
        return roles
