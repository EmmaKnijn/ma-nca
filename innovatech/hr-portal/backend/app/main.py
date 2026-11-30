from contextlib import asynccontextmanager
import logging
from typing import Optional
import uuid

from fastapi import Depends, FastAPI, HTTPException, Query, Response, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

from app.auth import Actor, require_hr_writer, require_portal_reader
from app.config import Settings, get_settings
from app.db import get_db, init_db
from app.freeipa import FreeIPAClient, FreeIPAError, generate_temp_password
from app.keycloak_admin import KeycloakAdminClient, KeycloakAdminError
from app.models import AuditLog, Employee, utcnow
from app.provisioner import ProvisionerError, WorkstationProvisionerClient
from app.schemas import (
    ActorResponse,
    AuditLogResponse,
    EmployeeCreateRequest,
    EmployeeOnboardResponse,
    EmployeeResponse,
    EmployeeUpdateRequest,
    OffboardRequest,
    OffboardResponse,
    RoleGroupResponse,
    WorkstationActionRequest,
)

logger = logging.getLogger(__name__)


def get_freeipa_client(settings: Settings = Depends(get_settings)) -> FreeIPAClient:
    return FreeIPAClient(settings)


def get_keycloak_admin_client(settings: Settings = Depends(get_settings)) -> KeycloakAdminClient:
    return KeycloakAdminClient(settings)


def get_provisioner_client(settings: Settings = Depends(get_settings)) -> WorkstationProvisionerClient:
    return WorkstationProvisionerClient(settings)


def _record_audit(
    db: Session,
    actor: Actor,
    action: str,
    *,
    employee: Optional[Employee] = None,
    target_employee_id: Optional[str] = None,
    target_ipa_uid: Optional[str] = None,
    outcome: str = "success",
    details: Optional[dict] = None,
    error_message: Optional[str] = None,
) -> None:
    entry = AuditLog(
        actor_uid=actor.username,
        actor_groups=list(actor.groups),
        action=action,
        target_employee_id=employee.id if employee else target_employee_id,
        target_ipa_uid=employee.ipa_uid if employee else target_ipa_uid,
        outcome=outcome,
        details=details or {},
        error_message=error_message,
    )
    db.add(entry)


def create_app(run_init_db: bool = True) -> FastAPI:
    settings = get_settings()
    logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO))

    @asynccontextmanager
    async def app_lifespan(_app: FastAPI):
        if run_init_db:
            init_db()
        yield

    app = FastAPI(title=settings.app_name, version="1.0.0", lifespan=app_lifespan)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.get("/healthz", tags=["health"])
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz", tags=["health"])
    def readyz(db: Session = Depends(get_db)) -> dict[str, str]:
        db.execute(text("SELECT 1"))
        return {"status": "ready"}

    @app.get("/api/me", response_model=ActorResponse, tags=["auth"])
    def get_me(actor: Actor = Depends(require_portal_reader)) -> ActorResponse:
        return ActorResponse(
            sub=actor.sub,
            username=actor.username,
            email=actor.email,
            groups=list(actor.groups),
            can_write=actor.can_write,
            is_admin=actor.is_admin,
        )

    @app.get("/api/roles", response_model=list[RoleGroupResponse], tags=["roles"])
    def list_roles(
        _actor: Actor = Depends(require_portal_reader),
        ipa: FreeIPAClient = Depends(get_freeipa_client),
    ) -> list[RoleGroupResponse]:
        try:
            groups = ipa.list_role_groups()
            return [RoleGroupResponse(**g) for g in groups]
        except FreeIPAError as exc:
            logger.warning("Failed to fetch role-* groups from FreeIPA: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Unable to list FreeIPA role groups: {exc}",
            ) from exc

    @app.get("/api/employees", response_model=list[EmployeeResponse], tags=["employees"])
    def list_employees(
        q: Optional[str] = Query(default=None, max_length=120),
        employee_status: Optional[str] = Query(default=None, alias="status"),
        _actor: Actor = Depends(require_portal_reader),
        db: Session = Depends(get_db),
    ) -> list[EmployeeResponse]:
        stmt = select(Employee).order_by(Employee.created_at.desc())
        if employee_status in ("active", "offboarded"):
            stmt = stmt.where(Employee.status == employee_status)
        if q:
            pattern = f"%{q.strip()}%"
            stmt = stmt.where(
                or_(
                    Employee.ipa_uid.ilike(pattern),
                    Employee.first_name.ilike(pattern),
                    Employee.last_name.ilike(pattern),
                    Employee.email.ilike(pattern),
                    Employee.department.ilike(pattern),
                )
            )
        rows = db.scalars(stmt).all()
        return [EmployeeResponse.model_validate(r) for r in rows]

    @app.get("/api/employees/{employee_id}", response_model=EmployeeResponse, tags=["employees"])
    def get_employee(
        employee_id: str,
        _actor: Actor = Depends(require_portal_reader),
        db: Session = Depends(get_db),
    ) -> EmployeeResponse:
        emp = db.get(Employee, employee_id)
        if emp is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employee not found.")
        return EmployeeResponse.model_validate(emp)

    @app.post(
        "/api/employees",
        response_model=EmployeeOnboardResponse,
        status_code=status.HTTP_201_CREATED,
        tags=["employees"],
    )
    def onboard_employee(
        payload: EmployeeCreateRequest,
        response: Response,
        actor: Actor = Depends(require_hr_writer),
        db: Session = Depends(get_db),
        ipa: FreeIPAClient = Depends(get_freeipa_client),
        provisioner: WorkstationProvisionerClient = Depends(get_provisioner_client),
    ) -> EmployeeOnboardResponse:
        # Ensure email uniqueness before touching FreeIPA
        existing = db.scalar(select(Employee).where(Employee.email == payload.email.lower()))
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An employee with this email address already exists.",
            )

        emp_uuid = uuid.uuid4()
        ipa_uid = f"emp-{emp_uuid.hex[:8]}"
        temp_password = generate_temp_password()
        ws_hostname = f"{ipa_uid}-ws01" if payload.provision_workstation else None

        try:
            ipa.create_user(
                uid=ipa_uid,
                first_name=payload.first_name.strip(),
                last_name=payload.last_name.strip(),
                email=payload.email.lower(),
                job_title=payload.job_title.strip(),
                temp_password=temp_password,
            )
            ipa.add_user_to_group(ipa_uid, "employees")
            for role in payload.roles:
                ipa.add_user_to_group(ipa_uid, role)
        except FreeIPAError as exc:
            _record_audit(
                db,
                actor,
                "employee.onboard",
                target_employee_id=str(emp_uuid),
                target_ipa_uid=ipa_uid,
                outcome="error",
                details={"email": payload.email.lower(), "roles": payload.roles},
                error_message=str(exc),
            )
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"FreeIPA onboarding failed: {exc}",
            ) from exc

        employee = Employee(
            id=str(emp_uuid),
            ipa_uid=ipa_uid,
            first_name=payload.first_name.strip(),
            last_name=payload.last_name.strip(),
            email=payload.email.lower(),
            department=payload.department.strip(),
            job_title=payload.job_title.strip(),
            roles=list(payload.roles),
            status="active",
            workstation_hostname=ws_hostname,
            workstation_status="none",
        )
        db.add(employee)

        dispatch_result: Optional[dict[str, str]] = None
        if payload.provision_workstation and ws_hostname:
            try:
                dispatch_result = provisioner.dispatch("provision", ipa_uid, ws_hostname)
                employee.workstation_status = "requested"
            except ProvisionerError as exc:
                logger.warning("Workstation dispatch skipped/failed for %s: %s", ipa_uid, exc)
                employee.workstation_status = "dispatch_failed"
                _record_audit(
                    db,
                    actor,
                    "workstation.provision_requested",
                    employee=employee,
                    outcome="error",
                    details={"workstation_hostname": ws_hostname},
                    error_message=str(exc),
                )

        # NEVER store or log temp_password in DB or audit log
        _record_audit(
            db,
            actor,
            "employee.onboard",
            employee=employee,
            outcome="success",
            details={
                "email": employee.email,
                "department": employee.department,
                "roles": employee.roles,
                "workstation_requested": payload.provision_workstation,
            },
        )
        db.commit()
        db.refresh(employee)

        response.headers["Cache-Control"] = "no-store"
        return EmployeeOnboardResponse(
            employee=EmployeeResponse.model_validate(employee),
            temporary_password=temp_password,
            workstation_dispatch=dispatch_result,
        )

    @app.patch("/api/employees/{employee_id}", response_model=EmployeeResponse, tags=["employees"])
    def update_employee(
        employee_id: str,
        payload: EmployeeUpdateRequest,
        actor: Actor = Depends(require_hr_writer),
        db: Session = Depends(get_db),
        ipa: FreeIPAClient = Depends(get_freeipa_client),
    ) -> EmployeeResponse:
        emp = db.get(Employee, employee_id)
        if emp is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employee not found.")
        if emp.status != "active":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot modify an offboarded employee.",
            )

        if payload.email is not None and payload.email.lower() != emp.email:
            duplicate = db.scalar(select(Employee).where(Employee.email == payload.email.lower()))
            if duplicate is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Another employee already uses this email address.",
                )

        changes: dict = {}
        try:
            ipa.update_user(
                uid=emp.ipa_uid,
                first_name=payload.first_name.strip() if payload.first_name is not None else None,
                last_name=payload.last_name.strip() if payload.last_name is not None else None,
                email=payload.email.lower() if payload.email is not None else None,
                job_title=payload.job_title.strip() if payload.job_title is not None else None,
            )

            if payload.roles is not None:
                old_roles = set(emp.roles or [])
                new_roles = set(payload.roles)
                to_add = sorted(new_roles - old_roles)
                to_remove = sorted(old_roles - new_roles)
                for role in to_add:
                    ipa.add_user_to_group(emp.ipa_uid, role)
                for role in to_remove:
                    ipa.remove_user_from_group(emp.ipa_uid, role)
                if to_add or to_remove:
                    changes["roles_added"] = to_add
                    changes["roles_removed"] = to_remove
                    emp.roles = sorted(new_roles)
        except FreeIPAError as exc:
            _record_audit(
                db,
                actor,
                "employee.update",
                employee=emp,
                outcome="error",
                details=changes,
                error_message=str(exc),
            )
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"FreeIPA update failed: {exc}",
            ) from exc

        if payload.first_name is not None:
            emp.first_name = payload.first_name.strip()
            changes["first_name"] = emp.first_name
        if payload.last_name is not None:
            emp.last_name = payload.last_name.strip()
            changes["last_name"] = emp.last_name
        if payload.email is not None:
            emp.email = payload.email.lower()
            changes["email"] = emp.email
        if payload.department is not None:
            emp.department = payload.department.strip()
            changes["department"] = emp.department
        if payload.job_title is not None:
            emp.job_title = payload.job_title.strip()
            changes["job_title"] = emp.job_title

        emp.updated_at = utcnow()
        _record_audit(db, actor, "employee.update", employee=emp, outcome="success", details=changes)
        db.commit()
        db.refresh(emp)
        return EmployeeResponse.model_validate(emp)

    @app.post(
        "/api/employees/{employee_id}/offboard",
        response_model=OffboardResponse,
        tags=["employees"],
    )
    def offboard_employee(
        employee_id: str,
        payload: OffboardRequest,
        actor: Actor = Depends(require_hr_writer),
        db: Session = Depends(get_db),
        ipa: FreeIPAClient = Depends(get_freeipa_client),
        kc_admin: KeycloakAdminClient = Depends(get_keycloak_admin_client),
        provisioner: WorkstationProvisionerClient = Depends(get_provisioner_client),
    ) -> OffboardResponse:
        emp = db.get(Employee, employee_id)
        if emp is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employee not found.")
        if emp.status == "offboarded":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Employee is already offboarded.",
            )

        # 1. Disable in FreeIPA (revokes Kerberos + workstation access immediately)
        try:
            ipa.disable_user(emp.ipa_uid)
        except FreeIPAError as exc:
            _record_audit(
                db,
                actor,
                "employee.offboard",
                employee=emp,
                outcome="error",
                details={"stage": "freeipa_disable"},
                error_message=str(exc),
            )
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Failed to disable user in FreeIPA: {exc}",
            ) from exc

        # 2. Immediately revoke active Keycloak SSO sessions (Check 1 in design doc)
        kc_revoked = False
        kc_error: Optional[str] = None
        try:
            kc_revoked = kc_admin.revoke_user_sessions(emp.ipa_uid)
        except KeycloakAdminError as exc:
            kc_error = str(exc)
            logger.error("Keycloak session revocation failed for %s: %s", emp.ipa_uid, exc)

        # 3. Optionally trigger workstation decommission workflow
        dispatch_result: Optional[dict[str, str]] = None
        if payload.decommission_workstation and emp.workstation_hostname:
            try:
                dispatch_result = provisioner.dispatch(
                    "decommission", emp.ipa_uid, emp.workstation_hostname
                )
                emp.workstation_status = "decommission_requested"
            except ProvisionerError as exc:
                logger.warning("Workstation decommission dispatch failed for %s: %s", emp.ipa_uid, exc)

        emp.status = "offboarded"
        emp.offboarded_at = utcnow()
        emp.updated_at = utcnow()

        _record_audit(
            db,
            actor,
            "employee.offboard",
            employee=emp,
            outcome="success" if kc_error is None else "partial",
            details={
                "reason": payload.reason,
                "freeipa_disabled": True,
                "keycloak_sessions_revoked": kc_revoked,
                "workstation_decommission_dispatched": dispatch_result is not None,
            },
            error_message=kc_error,
        )
        db.commit()
        db.refresh(emp)

        return OffboardResponse(
            employee=EmployeeResponse.model_validate(emp),
            freeipa_disabled=True,
            keycloak_sessions_revoked=kc_revoked,
            workstation_dispatch=dispatch_result,
        )

    @app.post(
        "/api/employees/{employee_id}/workstation",
        response_model=EmployeeResponse,
        tags=["workstations"],
    )
    def trigger_workstation_action(
        employee_id: str,
        payload: WorkstationActionRequest,
        actor: Actor = Depends(require_hr_writer),
        db: Session = Depends(get_db),
        provisioner: WorkstationProvisionerClient = Depends(get_provisioner_client),
    ) -> EmployeeResponse:
        emp = db.get(Employee, employee_id)
        if emp is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Employee not found.")
        if payload.action == "provision" and emp.status != "active":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot provision a workstation for an offboarded employee.",
            )

        ws_hostname = emp.workstation_hostname or f"{emp.ipa_uid}-ws01"
        try:
            dispatch_result = provisioner.dispatch(payload.action, emp.ipa_uid, ws_hostname)
        except ProvisionerError as exc:
            _record_audit(
                db,
                actor,
                f"workstation.{payload.action}_requested",
                employee=emp,
                outcome="error",
                details={"workstation_hostname": ws_hostname},
                error_message=str(exc),
            )
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=str(exc),
            ) from exc

        emp.workstation_hostname = ws_hostname
        emp.workstation_status = (
            "requested" if payload.action == "provision" else "decommission_requested"
        )
        emp.updated_at = utcnow()

        _record_audit(
            db,
            actor,
            f"workstation.{payload.action}_requested",
            employee=emp,
            outcome="success",
            details=dispatch_result,
        )
        db.commit()
        db.refresh(emp)
        return EmployeeResponse.model_validate(emp)

    @app.get("/api/audit-logs", response_model=list[AuditLogResponse], tags=["audit"])
    def list_audit_logs(
        limit: int = Query(default=100, ge=1, le=500),
        action: Optional[str] = Query(default=None, max_length=64),
        _actor: Actor = Depends(require_portal_reader),
        db: Session = Depends(get_db),
    ) -> list[AuditLogResponse]:
        stmt = select(AuditLog).order_by(AuditLog.timestamp.desc()).limit(limit)
        if action:
            stmt = stmt.where(AuditLog.action == action)
        rows = db.scalars(stmt).all()
        return [AuditLogResponse.model_validate(r) for r in rows]

    return app


app = create_app()
