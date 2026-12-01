from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth import Actor, get_current_actor
from app.config import Settings
from app.db import Base, get_db
from app.freeipa import FreeIPAClient, FreeIPAError, generate_temp_password, validate_managed_group
from app.main import (
    create_app,
    get_freeipa_client,
    get_keycloak_admin_client,
    get_provisioner_client,
)
from app.models import AuditLog, Employee


class FakeFreeIPA:
    def __init__(self) -> None:
        self.created_users: list[dict[str, Any]] = []
        self.updated_users: list[dict[str, Any]] = []
        self.added_memberships: list[tuple[str, str]] = []
        self.removed_memberships: list[tuple[str, str]] = []
        self.disabled_users: list[str] = []
        self.roles = [
            {"name": "role-developer", "description": "Software developers"},
            {"name": "role-finance", "description": "Finance team"},
        ]

    def create_user(self, uid: str, first_name: str, last_name: str, email: str, job_title: str, temp_password: str):
        self.created_users.append(
            {
                "uid": uid,
                "first_name": first_name,
                "last_name": last_name,
                "email": email,
                "job_title": job_title,
                "temp_password": temp_password,
            }
        )
        return {"value": uid}

    def update_user(self, uid: str, first_name=None, last_name=None, email=None, job_title=None):
        self.updated_users.append(
            {"uid": uid, "first_name": first_name, "last_name": last_name, "email": email, "job_title": job_title}
        )
        return {"value": uid}

    def add_user_to_group(self, uid: str, group_name: str):
        validate_managed_group(group_name)
        self.added_memberships.append((uid, group_name))
        return {"completed": 1}

    def remove_user_from_group(self, uid: str, group_name: str):
        validate_managed_group(group_name)
        self.removed_memberships.append((uid, group_name))
        return {"completed": 1}

    def disable_user(self, uid: str):
        self.disabled_users.append(uid)
        return {"result": True}

    def list_role_groups(self):
        return self.roles


class FakeKeycloakAdmin:
    def __init__(self) -> None:
        self.revoked: list[str] = []

    def revoke_user_sessions(self, username: str) -> bool:
        self.revoked.append(username)
        return True


class FakeProvisioner:
    def __init__(self) -> None:
        self.dispatches: list[tuple[str, str, str]] = []

    def dispatch(self, action: str, ipa_uid: str, workstation_hostname: str) -> dict[str, str]:
        self.dispatches.append((action, ipa_uid, workstation_hostname))
        return {
            "workflow": "workstation-provisioning.yml",
            "ref": "main",
            "action": action,
            "workstation_hostname": workstation_hostname,
        }


@pytest.fixture
def test_env():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    fake_ipa = FakeFreeIPA()
    fake_kc = FakeKeycloakAdmin()
    fake_prov = FakeProvisioner()
    current_actor = {"actor": Actor(sub="u-1", username="hr.admin", email="hr@innovatech.internal", groups=("hr-admin",))}

    app = create_app(run_init_db=False)

    def override_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_actor] = lambda: current_actor["actor"]
    app.dependency_overrides[get_freeipa_client] = lambda: fake_ipa
    app.dependency_overrides[get_keycloak_admin_client] = lambda: fake_kc
    app.dependency_overrides[get_provisioner_client] = lambda: fake_prov

    client = TestClient(app)
    return {
        "client": client,
        "session_factory": TestingSession,
        "ipa": fake_ipa,
        "kc": fake_kc,
        "prov": fake_prov,
        "actor": current_actor,
    }


def test_temp_password_meets_freeipa_policy():
    pw = generate_temp_password()
    assert len(pw) >= 16
    assert any(c.islower() for c in pw)
    assert any(c.isupper() for c in pw)
    assert any(c.isdigit() for c in pw)
    assert any(not c.isalnum() for c in pw)


def test_managed_group_guard_blocks_privileged_groups():
    validate_managed_group("employees")
    validate_managed_group("role-developer")
    with pytest.raises(FreeIPAError):
        validate_managed_group("admins")
    with pytest.raises(FreeIPAError):
        validate_managed_group("it-admin")


def test_onboard_update_offboard_lifecycle(test_env):
    client = test_env["client"]
    ipa = test_env["ipa"]
    kc = test_env["kc"]
    prov = test_env["prov"]
    Session = test_env["session_factory"]

    # 1. Onboard with role + workstation request
    resp = client.post(
        "/api/employees",
        json={
            "first_name": "Jane",
            "last_name": "Doe",
            "email": "jane.doe@innovatech.internal",
            "department": "Engineering",
            "job_title": "Backend Engineer",
            "roles": ["role-developer"],
            "provision_workstation": True,
        },
    )
    assert resp.status_code == 201
    assert resp.headers.get("cache-control") == "no-store"
    body = resp.json()
    emp = body["employee"]
    temp_pw = body["temporary_password"]

    assert emp["ipa_uid"].startswith("emp-")
    assert len(emp["ipa_uid"]) == 12
    assert len(temp_pw) >= 16
    assert emp["workstation_hostname"] == f"{emp['ipa_uid']}-ws01"
    assert emp["workstation_status"] == "requested"

    # FreeIPA user + employees + role-developer created
    assert len(ipa.created_users) == 1
    assert (emp["ipa_uid"], "employees") in ipa.added_memberships
    assert (emp["ipa_uid"], "role-developer") in ipa.added_memberships
    assert prov.dispatches == [("provision", emp["ipa_uid"], f"{emp['ipa_uid']}-ws01")]

    # Password MUST NEVER appear in DB or audit logs
    with Session() as db:
        stored_emp = db.get(Employee, emp["id"])
        assert stored_emp is not None
        assert not hasattr(stored_emp, "password")
        logs = db.scalars(select(AuditLog)).all()
        assert len(logs) == 1
        assert temp_pw not in str(logs[0].details)

    # 2. Update roles (remove role-developer, add role-finance)
    patch_resp = client.patch(
        f"/api/employees/{emp['id']}",
        json={"department": "Finance Ops", "roles": ["role-finance"]},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["roles"] == ["role-finance"]
    assert (emp["ipa_uid"], "role-finance") in ipa.added_memberships
    assert (emp["ipa_uid"], "role-developer") in ipa.removed_memberships

    # 3. Offboard (disable FreeIPA + revoke Keycloak session + decommission workstation)
    off_resp = client.post(
        f"/api/employees/{emp['id']}/offboard",
        json={"decommission_workstation": True, "reason": "Resignation"},
    )
    assert off_resp.status_code == 200
    off_body = off_resp.json()
    assert off_body["freeipa_disabled"] is True
    assert off_body["keycloak_sessions_revoked"] is True
    assert off_body["employee"]["status"] == "offboarded"
    assert ipa.disabled_users == [emp["ipa_uid"]]
    assert kc.revoked == [emp["ipa_uid"]]
    assert prov.dispatches[-1] == ("decommission", emp["ipa_uid"], f"{emp['ipa_uid']}-ws01")


def test_rbac_blocks_non_hr_users(test_env):
    client = test_env["client"]
    # Plain employee cannot read directory
    test_env["actor"]["actor"] = Actor(sub="u-2", username="emp-11111111", email=None, groups=("employees",))
    assert client.get("/api/employees").status_code == 403

    # IT admin can read directory & audit log, but cannot onboard/write
    test_env["actor"]["actor"] = Actor(sub="u-3", username="it.admin", email=None, groups=("it-admin",))
    assert client.get("/api/employees").status_code == 200
    assert client.get("/api/audit-logs").status_code == 200
    assert (
        client.post(
            "/api/employees",
            json={"first_name": "A", "last_name": "B", "email": "a@b.com"},
        ).status_code
        == 403
    )


def test_invalid_role_group_rejected_at_schema_layer(test_env):
    client = test_env["client"]
    resp = client.post(
        "/api/employees",
        json={
            "first_name": "Mallory",
            "last_name": "Admin",
            "email": "mallory@innovatech.internal",
            "roles": ["admins"],
        },
    )
    assert resp.status_code == 422


def test_freeipa_client_failover_to_replica(monkeypatch):
    settings = Settings(
        freeipa_servers="ipa1.example.internal,ipa2.example.internal",
        freeipa_username="svc-portal",
        freeipa_password="test-password-1234",
        freeipa_ca_cert="/etc/ssl/certs/ca-certificates.crt",
    )
    calls: list[str] = []

    class FakeHttpClient:
        def __init__(self, *args, **kwargs):
            assert kwargs.get("verify") == "/etc/ssl/certs/ca-certificates.crt"

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url: str, **kwargs):
            calls.append(url)
            if "ipa1.example.internal" in url:
                raise httpx.ConnectError("primary down")
            if url.endswith("/ipa/session/login_password"):
                return httpx.Response(200, request=httpx.Request("POST", url))
            return httpx.Response(
                200,
                request=httpx.Request("POST", url),
                json={"result": {"result": [{"cn": ["role-dev"], "description": ["Dev"]}]}, "error": None},
            )

    monkeypatch.setattr(httpx, "Client", FakeHttpClient)
    ipa = FreeIPAClient(settings)
    roles = ipa.list_role_groups()
    assert roles == [{"name": "role-dev", "description": "Dev"}]
    assert any("ipa1.example.internal" in u for u in calls)
    assert any("ipa2.example.internal" in u for u in calls)


def test_freeipa_create_user_sets_future_password_expiration(monkeypatch):
    settings = Settings(
        freeipa_servers="ipa1.example.internal",
        freeipa_username="svc-portal",
        freeipa_password="test-password-1234",
        freeipa_ca_cert="/etc/ssl/certs/ca-certificates.crt",
    )
    captured: list[dict[str, Any]] = []

    class FakeHttpClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url: str, **kwargs):
            if url.endswith("/ipa/session/login_password"):
                return httpx.Response(200, request=httpx.Request("POST", url))
            captured.append(kwargs["json"])
            return httpx.Response(
                200,
                request=httpx.Request("POST", url),
                json={"result": {"value": "emp-12345678"}, "error": None},
            )

    monkeypatch.setattr(httpx, "Client", FakeHttpClient)
    ipa = FreeIPAClient(settings)
    ipa.create_user(
        uid="emp-12345678",
        first_name="Jane",
        last_name="Doe",
        email="jane.doe@innovatech.internal",
        job_title="Engineer",
        temp_password="TempPassword!2026#",
    )

    assert len(captured) == 1
    assert captured[0]["method"] == "user_add"
    opts = captured[0]["params"][1]
    setattr_vals = opts.get("setattr") or []
    assert any(v.startswith("krbpasswordexpiration=") and v.endswith("Z") for v in setattr_vals)
