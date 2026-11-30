export interface RuntimeConfig {
  keycloakUrl: string;
  keycloakRealm: string;
  keycloakClientId: string;
  apiBaseUrl: string;
}

export interface Actor {
  sub: string;
  username: string;
  email: string | null;
  groups: string[];
  can_write: boolean;
  is_admin: boolean;
}

export interface RoleGroup {
  name: string;
  description: string;
}

export interface Employee {
  id: string;
  ipa_uid: string;
  first_name: string;
  last_name: string;
  email: string;
  department: string;
  job_title: string;
  roles: string[];
  status: "active" | "offboarded" | string;
  workstation_hostname: string | null;
  workstation_status: string;
  created_at: string;
  updated_at: string;
  offboarded_at: string | null;
}

export interface EmployeeCreatePayload {
  first_name: string;
  last_name: string;
  email: string;
  department: string;
  job_title: string;
  roles: string[];
  provision_workstation: boolean;
}

export interface EmployeeUpdatePayload {
  first_name?: string;
  last_name?: string;
  email?: string;
  department?: string;
  job_title?: string;
  roles?: string[];
}

export interface EmployeeOnboardResult {
  employee: Employee;
  temporary_password: string;
  password_notice: string;
  workstation_dispatch: Record<string, string> | null;
}

export interface OffboardResult {
  employee: Employee;
  freeipa_disabled: boolean;
  keycloak_sessions_revoked: boolean;
  workstation_dispatch: Record<string, string> | null;
}

export interface AuditLogEntry {
  id: number;
  timestamp: string;
  actor_uid: string;
  actor_groups: string[];
  action: string;
  target_employee_id: string | null;
  target_ipa_uid: string | null;
  outcome: string;
  details: Record<string, unknown>;
  error_message: string | null;
}
