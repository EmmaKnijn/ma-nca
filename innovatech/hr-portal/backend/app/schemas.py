import re
from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.freeipa import ROLE_GROUP_RE

# Allow internal/private TLDs (.internal, .local, .arpa) rejected by email-validator's EmailStr
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _validate_email(value: str) -> str:
    cleaned = value.strip().lower()
    if len(cleaned) > 255 or not EMAIL_RE.match(cleaned):
        raise ValueError("Invalid email address format (expected user@domain.tld).")
    return cleaned


def _validate_roles(roles: list[str]) -> list[str]:
    cleaned: list[str] = []
    for role in roles:
        r = role.strip()
        if not ROLE_GROUP_RE.match(r):
            raise ValueError(
                f"Invalid role group '{role}'. Only FreeIPA role-* groups (lowercase alphanumeric/hyphen) are allowed."
            )
        if r not in cleaned:
            cleaned.append(r)
    return cleaned


class ActorResponse(BaseModel):
    sub: str
    username: str
    email: Optional[str] = None
    groups: list[str]
    can_write: bool
    is_admin: bool


class RoleGroupResponse(BaseModel):
    name: str
    description: str = ""


class EmployeeCreateRequest(BaseModel):
    first_name: str = Field(min_length=1, max_length=120)
    last_name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=3, max_length=255)
    department: str = Field(default="", max_length=120)
    job_title: str = Field(default="", max_length=120)
    roles: list[str] = Field(default_factory=list)
    provision_workstation: bool = False

    @field_validator("email")
    @classmethod
    def check_email(cls, v: str) -> str:
        return _validate_email(v)

    @field_validator("roles")
    @classmethod
    def check_roles(cls, v: list[str]) -> list[str]:
        return _validate_roles(v)


class EmployeeUpdateRequest(BaseModel):
    first_name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    last_name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    email: Optional[str] = Field(default=None, min_length=3, max_length=255)
    department: Optional[str] = Field(default=None, max_length=120)
    job_title: Optional[str] = Field(default=None, max_length=120)
    roles: Optional[list[str]] = None

    @field_validator("email")
    @classmethod
    def check_email(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        return _validate_email(v)

    @field_validator("roles")
    @classmethod
    def check_roles(cls, v: Optional[list[str]]) -> Optional[list[str]]:
        if v is None:
            return None
        return _validate_roles(v)


class OffboardRequest(BaseModel):
    decommission_workstation: bool = True
    reason: str = Field(default="", max_length=300)


class WorkstationActionRequest(BaseModel):
    action: Literal["provision", "decommission"]


class EmployeeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    ipa_uid: str
    first_name: str
    last_name: str
    email: str
    department: str
    job_title: str
    roles: list[str]
    status: str
    workstation_hostname: Optional[str]
    workstation_status: str
    created_at: datetime
    updated_at: datetime
    offboarded_at: Optional[datetime]


class EmployeeOnboardResponse(BaseModel):
    employee: EmployeeResponse
    temporary_password: str
    password_notice: str = (
        "This one-time initial password is NOT stored by the HR Portal and expires immediately on first login. "
        "Deliver it out-of-band; the employee must rotate it and enrol a FreeIPA TOTP token."
    )
    workstation_dispatch: Optional[dict[str, str]] = None


class OffboardResponse(BaseModel):
    employee: EmployeeResponse
    freeipa_disabled: bool
    keycloak_sessions_revoked: bool
    workstation_dispatch: Optional[dict[str, str]] = None


class AuditLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    timestamp: datetime
    actor_uid: str
    actor_groups: list[str]
    action: str
    target_employee_id: Optional[str]
    target_ipa_uid: Optional[str]
    outcome: str
    details: dict[str, Any]
    error_message: Optional[str]
