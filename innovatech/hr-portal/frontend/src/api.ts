import { getValidAccessToken } from "./oidc";
import type {
  Actor,
  AuditLogEntry,
  Employee,
  EmployeeCreatePayload,
  EmployeeOnboardResult,
  EmployeeUpdatePayload,
  OffboardResult,
  RoleGroup,
  RuntimeConfig,
} from "./types";

async function apiRequest<T>(
  cfg: RuntimeConfig,
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const token = await getValidAccessToken(cfg);
  if (!token) {
    throw new Error("Session expired. Please sign in again.");
  }

  const base = cfg.apiBaseUrl.replace(/\/$/, "");
  const resp = await fetch(`${base}${path}`, {
    ...options,
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
      ...(options.headers ?? {}),
    },
  });

  if (!resp.ok) {
    let detail = `Request failed (HTTP ${resp.status})`;
    try {
      const errBody = (await resp.json()) as {
        detail?: string | Array<{ msg?: string; loc?: Array<string | number> }>;
      };
      if (typeof errBody.detail === "string") {
        detail = errBody.detail;
      } else if (Array.isArray(errBody.detail)) {
        detail = errBody.detail
          .map((item) => {
            const field = item.loc ? item.loc[item.loc.length - 1] : null;
            return field ? `${String(field)}: ${item.msg ?? "invalid value"}` : (item.msg ?? "invalid value");
          })
          .join("; ");
      }
    } catch {
      // keep generic error
    }
    throw new Error(detail);
  }

  return (await resp.json()) as T;
}

export const api = {
  getMe: (cfg: RuntimeConfig) => apiRequest<Actor>(cfg, "/api/me"),

  listRoles: (cfg: RuntimeConfig) => apiRequest<RoleGroup[]>(cfg, "/api/roles"),

  listEmployees: (cfg: RuntimeConfig, query?: string, statusFilter?: string) => {
    const params = new URLSearchParams();
    if (query) params.set("q", query);
    if (statusFilter && statusFilter !== "all") params.set("status", statusFilter);
    const qs = params.toString();
    return apiRequest<Employee[]>(cfg, `/api/employees${qs ? `?${qs}` : ""}`);
  },

  onboardEmployee: (cfg: RuntimeConfig, payload: EmployeeCreatePayload) =>
    apiRequest<EmployeeOnboardResult>(cfg, "/api/employees", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateEmployee: (cfg: RuntimeConfig, id: string, payload: EmployeeUpdatePayload) =>
    apiRequest<Employee>(cfg, `/api/employees/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  offboardEmployee: (
    cfg: RuntimeConfig,
    id: string,
    decommissionWorkstation: boolean,
    reason: string
  ) =>
    apiRequest<OffboardResult>(cfg, `/api/employees/${encodeURIComponent(id)}/offboard`, {
      method: "POST",
      body: JSON.stringify({
        decommission_workstation: decommissionWorkstation,
        reason,
      }),
    }),

  triggerWorkstation: (cfg: RuntimeConfig, id: string, action: "provision" | "decommission") =>
    apiRequest<Employee>(cfg, `/api/employees/${encodeURIComponent(id)}/workstation`, {
      method: "POST",
      body: JSON.stringify({ action }),
    }),

  listAuditLogs: (cfg: RuntimeConfig, limit = 100) =>
    apiRequest<AuditLogEntry[]>(cfg, `/api/audit-logs?limit=${limit}`),
};
