import { FormEvent, useEffect, useMemo, useState } from "react";
import { api } from "./api";
import {
  completeLoginIfCallback,
  loadRuntimeConfig,
  logout,
  startLogin,
} from "./oidc";
import type {
  Actor,
  AuditLogEntry,
  Employee,
  EmployeeOnboardResult,
  OffboardResult,
  RoleGroup,
  RuntimeConfig,
} from "./types";

type Tab = "employees" | "audit";

export function App() {
  const [config, setConfig] = useState<RuntimeConfig | null>(null);
  const [actor, setActor] = useState<Actor | null>(null);
  const [authReady, setAuthReady] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [activeTab, setActiveTab] = useState<Tab>("employees");
  const [employees, setEmployees] = useState<Employee[]>([]);
  const [roles, setRoles] = useState<RoleGroup[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditLogEntry[]>([]);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [loading, setLoading] = useState(false);

  // Onboard modal state
  const [showOnboard, setShowOnboard] = useState(false);
  const [onboardResult, setOnboardResult] = useState<EmployeeOnboardResult | null>(null);
  const [copiedPw, setCopiedPw] = useState(false);
  const [firstName, setFirstName] = useState("");
  const [lastName, setLastName] = useState("");
  const [email, setEmail] = useState("");
  const [department, setDepartment] = useState("");
  const [jobTitle, setJobTitle] = useState("");
  const [selectedRoles, setSelectedRoles] = useState<string[]>([]);
  const [provisionWs, setProvisionWs] = useState(true);
  const [submitting, setSubmitting] = useState(false);

  // Manage / Edit / Offboard modal state
  const [editing, setEditing] = useState<Employee | null>(null);
  const [editDept, setEditDept] = useState("");
  const [editTitle, setEditTitle] = useState("");
  const [editRoles, setEditRoles] = useState<string[]>([]);
  const [offboardReason, setOffboardReason] = useState("");
  const [decommWs, setDecommWs] = useState(true);
  const [offboardResult, setOffboardResult] = useState<OffboardResult | null>(null);

  useEffect(() => {
    (async () => {
      try {
        const cfg = await loadRuntimeConfig();
        setConfig(cfg);
        const tokens = await completeLoginIfCallback(cfg);
        if (tokens) {
          const me = await api.getMe(cfg);
          setActor(me);
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : "Initialization failed.");
      } finally {
        setAuthReady(true);
      }
    })();
  }, []);

  const refreshData = async (cfg: RuntimeConfig) => {
    setLoading(true);
    setError(null);
    try {
      const [empList, logList] = await Promise.all([
        api.listEmployees(cfg, search, statusFilter),
        api.listAuditLogs(cfg, 100),
      ]);
      setEmployees(empList);
      setAuditLogs(logList);
      try {
        const roleList = await api.listRoles(cfg);
        setRoles(roleList);
      } catch {
        // FreeIPA role list is optional if no role-* groups exist yet
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load portal data.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (config && actor) {
      void refreshData(config);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [config, actor, statusFilter]);

  const stats = useMemo(() => {
    const active = employees.filter((e) => e.status === "active").length;
    const offboarded = employees.filter((e) => e.status === "offboarded").length;
    const workstations = employees.filter(
      (e) => e.workstation_status === "requested" || e.workstation_status === "provisioned"
    ).length;
    return { active, offboarded, workstations };
  }, [employees]);

  const toggleItem = (list: string[], value: string): string[] =>
    list.includes(value) ? list.filter((x) => x !== value) : [...list, value];

  const copyToClipboard = async (text: string) => {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
      } else {
        const ta = document.createElement("textarea");
        ta.value = text;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.focus();
        ta.select();
        document.execCommand("copy");
        document.body.removeChild(ta);
      }
      setCopiedPw(true);
      setTimeout(() => setCopiedPw(false), 2000);
    } catch {
      setError("Could not copy automatically — please select and copy the password manually.");
    }
  };

  const handleOnboardSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!config) return;
    setSubmitting(true);
    setError(null);
    try {
      const result = await api.onboardEmployee(config, {
        first_name: firstName,
        last_name: lastName,
        email,
        department,
        job_title: jobTitle,
        roles: selectedRoles,
        provision_workstation: provisionWs,
      });
      setOnboardResult(result);
      setFirstName("");
      setLastName("");
      setEmail("");
      setDepartment("");
      setJobTitle("");
      setSelectedRoles([]);
      await refreshData(config);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Onboarding failed.");
    } finally {
      setSubmitting(false);
    }
  };

  const openManageModal = (emp: Employee) => {
    setEditing(emp);
    setEditDept(emp.department);
    setEditTitle(emp.job_title);
    setEditRoles(emp.roles);
    setOffboardReason("");
    setDecommWs(true);
    setOffboardResult(null);
  };

  const handleSaveEdit = async (e: FormEvent) => {
    e.preventDefault();
    if (!config || !editing) return;
    setSubmitting(true);
    setError(null);
    try {
      await api.updateEmployee(config, editing.id, {
        department: editDept,
        job_title: editTitle,
        roles: editRoles,
      });
      setNotice(`Updated ${editing.ipa_uid} in FreeIPA and HR directory.`);
      setEditing(null);
      await refreshData(config);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Update failed.");
    } finally {
      setSubmitting(false);
    }
  };

  const handleWorkstationAction = async (emp: Employee, action: "provision" | "decommission") => {
    if (!config) return;
    setSubmitting(true);
    setError(null);
    try {
      const updated = await api.triggerWorkstation(config, emp.id, action);
      setEditing(updated);
      setNotice(`Dispatched workstation ${action} workflow for ${emp.ipa_uid}.`);
      await refreshData(config);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Workstation trigger failed.");
    } finally {
      setSubmitting(false);
    }
  };

  const handleOffboard = async () => {
    if (!config || !editing) return;
    setSubmitting(true);
    setError(null);
    try {
      const res = await api.offboardEmployee(config, editing.id, decommWs, offboardReason);
      setOffboardResult(res);
      setEditing(res.employee);
      await refreshData(config);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Offboarding failed.");
    } finally {
      setSubmitting(false);
    }
  };

  if (!authReady) {
    return (
      <div className="auth-card">
        <h2>Innovatech HR Portal</h2>
        <p>Connecting to identity provider...</p>
      </div>
    );
  }

  if (!actor) {
    return (
      <div className="auth-card">
        <h2>Innovatech HR Portal</h2>
        <p>
          Sign in with your FreeIPA identity via Keycloak SSO (password + TOTP).
        </p>
        {error && <div className="alert alert-error">{error}</div>}
        <button
          type="button"
          className="btn btn-primary"
          disabled={!config}
          onClick={() => config && void startLogin(config)}
        >
          Sign in with Keycloak SSO
        </button>
      </div>
    );
  }

  return (
    <>
      <header className="topbar">
        <div className="brand">
          <div>
            <h1>Innovatech HR Portal</h1>
            <div className="brand-sub">FreeIPA Identity &amp; Workstation Lifecycle</div>
          </div>
        </div>
        <div className="user-pill">
          <span>
            <strong>{actor.username}</strong>{" "}
            {actor.groups.map((g) => (
              <span key={g} className="badge">
                {g}
              </span>
            ))}
          </span>
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => config && logout(config)}
          >
            Sign out
          </button>
        </div>
      </header>

      <main className="container">
        {error && <div className="alert alert-error">{error}</div>}
        {notice && <div className="alert alert-success">{notice}</div>}

        <section className="stats-grid">
          <div className="stat-card">
            <div className="stat-label">Active Employees</div>
            <div className="stat-value">{stats.active}</div>
          </div>
          <div className="stat-card">
            <div className="stat-label">Offboarded</div>
            <div className="stat-value">{stats.offboarded}</div>
          </div>
          <div className="stat-card">
            <div className="stat-label">Workstations Active / Requested</div>
            <div className="stat-value">{stats.workstations}</div>
          </div>
          <div className="stat-card">
            <div className="stat-label">FreeIPA Role Groups</div>
            <div className="stat-value">{roles.length}</div>
          </div>
        </section>

        <nav className="tabs">
          <button
            type="button"
            className={`tab-btn ${activeTab === "employees" ? "active" : ""}`}
            onClick={() => setActiveTab("employees")}
          >
            Employee Directory
          </button>
          <button
            type="button"
            className={`tab-btn ${activeTab === "audit" ? "active" : ""}`}
            onClick={() => setActiveTab("audit")}
          >
            Audit Log ({auditLogs.length})
          </button>
        </nav>

        {activeTab === "employees" ? (
          <>
            <div className="toolbar">
              <div className="toolbar-left">
                <input
                  type="text"
                  placeholder="Search name, emp-ID, email, dept..."
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
                <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
                  <option value="all">All statuses</option>
                  <option value="active">Active</option>
                  <option value="offboarded">Offboarded</option>
                </select>
                <button
                  type="button"
                  className="btn"
                  disabled={loading}
                  onClick={() => config && void refreshData(config)}
                >
                  {loading ? "Loading..." : "Search"}
                </button>
              </div>

              {actor.can_write && (
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={() => {
                    setOnboardResult(null);
                    setShowOnboard(true);
                  }}
                >
                  + Onboard Employee
                </button>
              )}
            </div>

            <div className="card">
              <table>
                <thead>
                  <tr>
                    <th>FreeIPA UID</th>
                    <th>Employee</th>
                    <th>Department / Title</th>
                    <th>Roles</th>
                    <th>Workstation</th>
                    <th>Status</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {employees.length === 0 ? (
                    <tr>
                      <td colSpan={7}>No employees found.</td>
                    </tr>
                  ) : (
                    employees.map((emp) => (
                      <tr key={emp.id}>
                        <td className="mono">{emp.ipa_uid}</td>
                        <td>
                          <strong>
                            {emp.first_name} {emp.last_name}
                          </strong>
                          <div style={{ fontSize: "0.82rem", color: "#5a667a" }}>{emp.email}</div>
                        </td>
                        <td>
                          {emp.department || "—"}
                          <div style={{ fontSize: "0.82rem", color: "#5a667a" }}>
                            {emp.job_title || ""}
                          </div>
                        </td>
                        <td>
                          {emp.roles.length === 0 ? (
                            <span style={{ color: "#5a667a" }}>—</span>
                          ) : (
                            emp.roles.map((r) => (
                              <span key={r} className="badge">
                                {r}
                              </span>
                            ))
                          )}
                        </td>
                        <td>
                          {emp.workstation_hostname ? (
                            <div>
                              <span className="mono">{emp.workstation_hostname}</span>
                              <div>
                                <span className="badge badge-warn">{emp.workstation_status}</span>
                              </div>
                            </div>
                          ) : (
                            <span style={{ color: "#5a667a" }}>None</span>
                          )}
                        </td>
                        <td>
                          <span
                            className={`badge ${
                              emp.status === "active" ? "badge-active" : "badge-offboarded"
                            }`}
                          >
                            {emp.status}
                          </span>
                        </td>
                        <td>
                          {actor.can_write ? (
                            <button
                              type="button"
                              className="btn btn-sm"
                              onClick={() => openManageModal(emp)}
                            >
                              Manage
                            </button>
                          ) : (
                            <span style={{ color: "#5a667a", fontSize: "0.8rem" }}>Read-only</span>
                          )}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </>
        ) : (
          <div className="card">
            <table>
              <thead>
                <tr>
                  <th>Time (UTC)</th>
                  <th>Actor</th>
                  <th>Action</th>
                  <th>Target UID</th>
                  <th>Outcome</th>
                  <th>Details</th>
                </tr>
              </thead>
              <tbody>
                {auditLogs.map((entry) => (
                  <tr key={entry.id}>
                    <td className="mono">{new Date(entry.timestamp).toISOString()}</td>
                    <td className="mono">{entry.actor_uid}</td>
                    <td>{entry.action}</td>
                    <td className="mono">{entry.target_ipa_uid ?? "—"}</td>
                    <td>
                      <span
                        className={`badge ${
                          entry.outcome === "success" ? "badge-active" : "badge-offboarded"
                        }`}
                      >
                        {entry.outcome}
                      </span>
                    </td>
                    <td className="mono" style={{ maxWidth: 320, wordBreak: "break-word" }}>
                      {entry.error_message || JSON.stringify(entry.details)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </main>

      {showOnboard && (
        <div className="modal-backdrop">
          <div className="modal">
            {onboardResult ? (
              <>
                <h3>Employee Onboarded</h3>
                <div className="alert alert-warn">{onboardResult.password_notice}</div>
                <p>
                  <strong>FreeIPA Login:</strong>{" "}
                  <span className="mono">{onboardResult.employee.ipa_uid}</span>
                </p>
                <div className="secret-box">
                  <span className="mono">{onboardResult.temporary_password}</span>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => void copyToClipboard(onboardResult.temporary_password)}
                  >
                    {copiedPw ? "Copied!" : "Copy"}
                  </button>
                </div>
                {onboardResult.workstation_dispatch && (
                  <div className="alert alert-success">
                    Workstation provisioning dispatched for{" "}
                    <span className="mono">{onboardResult.employee.workstation_hostname}</span>.
                  </div>
                )}
                <div className="modal-actions">
                  <button
                    type="button"
                    className="btn btn-primary"
                    onClick={() => {
                      setOnboardResult(null);
                      setShowOnboard(false);
                    }}
                  >
                    Done
                  </button>
                </div>
              </>
            ) : (
              <form onSubmit={handleOnboardSubmit}>
                <h3>Onboard New Employee</h3>
                {error && <div className="alert alert-error">{error}</div>}
                <div className="form-grid">
                  <div className="form-field">
                    <label>First Name</label>
                    <input
                      type="text"
                      required
                      value={firstName}
                      onChange={(e) => setFirstName(e.target.value)}
                    />
                  </div>
                  <div className="form-field">
                    <label>Last Name</label>
                    <input
                      type="text"
                      required
                      value={lastName}
                      onChange={(e) => setLastName(e.target.value)}
                    />
                  </div>
                </div>
                <div className="form-field">
                  <label>Email</label>
                  <input
                    type="email"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                  />
                </div>
                <div className="form-grid">
                  <div className="form-field">
                    <label>Department</label>
                    <input
                      type="text"
                      value={department}
                      onChange={(e) => setDepartment(e.target.value)}
                    />
                  </div>
                  <div className="form-field">
                    <label>Job Title</label>
                    <input
                      type="text"
                      value={jobTitle}
                      onChange={(e) => setJobTitle(e.target.value)}
                    />
                  </div>
                </div>
                <div className="form-field">
                  <label>FreeIPA Role Groups (managed in Git)</label>
                  <div className="roles-box">
                    {roles.length === 0 ? (
                      <span style={{ color: "#5a667a", fontSize: "0.85rem" }}>
                        No role-* groups defined in FreeIPA yet.
                      </span>
                    ) : (
                      roles.map((r) => (
                        <label key={r.name} className="checkbox-label">
                          <input
                            type="checkbox"
                            checked={selectedRoles.includes(r.name)}
                            onChange={() => setSelectedRoles((cur) => toggleItem(cur, r.name))}
                          />
                          <span className="mono">{r.name}</span>
                        </label>
                      ))
                    )}
                  </div>
                </div>
                <label className="checkbox-label">
                  <input
                    type="checkbox"
                    checked={provisionWs}
                    onChange={(e) => setProvisionWs(e.target.checked)}
                  />
                  Trigger Fedora 45 KDE workstation provisioning workflow
                </label>
                <div className="modal-actions">
                  <button
                    type="button"
                    className="btn"
                    onClick={() => setShowOnboard(false)}
                  >
                    Cancel
                  </button>
                  <button type="submit" className="btn btn-primary" disabled={submitting}>
                    {submitting ? "Creating in FreeIPA..." : "Onboard Employee"}
                  </button>
                </div>
              </form>
            )}
          </div>
        </div>
      )}

      {editing && (
        <div className="modal-backdrop">
          <div className="modal">
            <h3>
              Manage {editing.first_name} {editing.last_name}{" "}
              <span className="mono">({editing.ipa_uid})</span>
            </h3>

            {offboardResult && (
              <div className="alert alert-success">
                Offboarded: FreeIPA disabled ({String(offboardResult.freeipa_disabled)}), Keycloak
                sessions revoked ({String(offboardResult.keycloak_sessions_revoked)}).
              </div>
            )}

            {editing.status === "active" && (
              <>
                <form onSubmit={handleSaveEdit}>
                  <div className="form-grid">
                    <div className="form-field">
                      <label>Department</label>
                      <input
                        type="text"
                        value={editDept}
                        onChange={(e) => setEditDept(e.target.value)}
                      />
                    </div>
                    <div className="form-field">
                      <label>Job Title</label>
                      <input
                        type="text"
                        value={editTitle}
                        onChange={(e) => setEditTitle(e.target.value)}
                      />
                    </div>
                  </div>
                  <div className="form-field">
                    <label>Role Groups</label>
                    <div className="roles-box">
                      {roles.length === 0 ? (
                        <span style={{ color: "#5a667a", fontSize: "0.85rem" }}>
                          No role-* groups available.
                        </span>
                      ) : (
                        roles.map((r) => (
                          <label key={r.name} className="checkbox-label">
                            <input
                              type="checkbox"
                              checked={editRoles.includes(r.name)}
                              onChange={() => setEditRoles((cur) => toggleItem(cur, r.name))}
                            />
                            <span className="mono">{r.name}</span>
                          </label>
                        ))
                      )}
                    </div>
                  </div>
                  <div className="modal-actions">
                    <button type="submit" className="btn btn-primary" disabled={submitting}>
                      Save Changes
                    </button>
                  </div>
                </form>

                <hr style={{ border: "none", borderTop: "1px solid #dce1e8", margin: "1.25rem 0" }} />

                <div style={{ marginBottom: "1rem" }}>
                  <strong>Workstation Provisioning</strong>
                  <div style={{ display: "flex", gap: "0.5rem", marginTop: "0.5rem" }}>
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={submitting}
                      onClick={() => void handleWorkstationAction(editing, "provision")}
                    >
                      Provision Workstation
                    </button>
                    {editing.workstation_hostname && (
                      <button
                        type="button"
                        className="btn btn-sm"
                        disabled={submitting}
                        onClick={() => void handleWorkstationAction(editing, "decommission")}
                      >
                        Decommission Workstation
                      </button>
                    )}
                  </div>
                </div>

                <hr style={{ border: "none", borderTop: "1px solid #dce1e8", margin: "1.25rem 0" }} />

                <div>
                  <strong style={{ color: "#c62828" }}>Offboard Employee</strong>
                  <p style={{ fontSize: "0.85rem", color: "#5a667a", marginTop: "0.25rem" }}>
                    Immediately disables the account in FreeIPA and revokes active Keycloak SSO
                    sessions.
                  </p>
                  <div className="form-field">
                    <label>Reason (audit log)</label>
                    <input
                      type="text"
                      placeholder="e.g. End of contract"
                      value={offboardReason}
                      onChange={(e) => setOffboardReason(e.target.value)}
                    />
                  </div>
                  {editing.workstation_hostname && (
                    <label className="checkbox-label">
                      <input
                        type="checkbox"
                        checked={decommWs}
                        onChange={(e) => setDecommWs(e.target.checked)}
                      />
                      Also dispatch workstation decommission workflow
                    </label>
                  )}
                  <div className="modal-actions">
                    <button
                      type="button"
                      className="btn btn-danger"
                      disabled={submitting}
                      onClick={() => void handleOffboard()}
                    >
                      Confirm Offboarding
                    </button>
                  </div>
                </div>
              </>
            )}

            <div className="modal-actions">
              <button type="button" className="btn" onClick={() => setEditing(null)}>
                Close
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
