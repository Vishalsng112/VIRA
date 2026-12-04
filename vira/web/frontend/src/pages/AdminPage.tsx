import { useEffect, useState } from "preact/hooks";
import { api } from "../api";
import { Icon } from "../components/Icon";
import type { Principal } from "../types";

type Tab = "users" | "organizations" | "family";

export function AdminPage({ user }: { user: Principal }) {
  const [tab, setTab] = useState<Tab>("users");
  const [users, setUsers] = useState<any[]>([]);
  const [organizations, setOrganizations] = useState<any[]>([]);
  const [households, setHouseholds] = useState<any[]>([]);
  const [selectedOrg, setSelectedOrg] = useState<any | null>(null);
  const [orgMembers, setOrgMembers] = useState<any[]>([]);
  const [selectedHousehold, setSelectedHousehold] = useState<any | null>(null);
  const [householdMembers, setHouseholdMembers] = useState<any[]>([]);
  const [notebooks, setNotebooks] = useState<any[]>([]);
  const [recoveryCode, setRecoveryCode] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const admin = user.roles.includes("admin");

  async function loadUsers() {
    try { setUsers(await api<any[]>("/api/v1/admin/users")); }
    catch (err) { setError(err instanceof Error ? err.message : "User load failed"); }
  }
  async function loadOrganizations() {
    try {
      const data = await api<any[]>("/api/v1/organizations");
      setOrganizations(data || []);
      if (!selectedOrg && data?.length) selectOrganization(data[0]);
    } catch (err) { setError(err instanceof Error ? err.message : "Organization load failed"); }
  }
  async function loadHouseholds() {
    try {
      const data = await api<any[]>("/api/v1/family/households");
      setHouseholds(data || []);
      if (!selectedHousehold && data?.length) selectHousehold(data[0]);
    } catch (err) { setError(err instanceof Error ? err.message : "Household load failed"); }
  }
  async function selectOrganization(organization: any) {
    setSelectedOrg(organization);
    try { setOrgMembers(await api<any[]>(`/api/v1/organizations/${encodeURIComponent(organization.organization_id)}/members`)); }
    catch { setOrgMembers([]); }
  }
  async function selectHousehold(household: any) {
    setSelectedHousehold(household);
    try {
      const [members, books] = await Promise.all([
        api<any[]>(`/api/v1/family/households/${encodeURIComponent(household.household_id)}/members`),
        api<any[]>(`/api/v1/family/households/${encodeURIComponent(household.household_id)}/notebooks`),
      ]);
      setHouseholdMembers(members || []); setNotebooks(books || []);
    } catch { setHouseholdMembers([]); setNotebooks([]); }
  }
  useEffect(() => {
    if (!admin) return;
    if (tab === "users") loadUsers();
    if (tab === "organizations") loadOrganizations();
    if (tab === "family") loadHouseholds();
  }, [tab, admin]);

  async function createUser(event: Event) {
    event.preventDefault(); setError(""); setMessage("");
    const form = event.currentTarget as HTMLFormElement;
    const values = Object.fromEntries(new FormData(form).entries());
    try {
      await api("/api/v1/admin/users", { method: "POST", body: JSON.stringify(values) });
      form.reset(); setMessage("User created."); await loadUsers();
    } catch (err) { setError(err instanceof Error ? err.message : "Create failed"); }
  }
  async function updateUser(publicId: string, patch: any) {
    try {
      await api(`/api/v1/admin/users/${encodeURIComponent(publicId)}`, { method: "PATCH", body: JSON.stringify(patch) });
      await loadUsers();
    } catch (err) { setError(err instanceof Error ? err.message : "Update failed"); }
  }
  async function deleteUser(publicId: string) {
    if (!confirm("Delete this user?")) return;
    try { await api(`/api/v1/admin/users/${encodeURIComponent(publicId)}`, { method: "DELETE" }); await loadUsers(); }
    catch (err) { setError(err instanceof Error ? err.message : "Delete failed"); }
  }
  async function issueRecovery(publicId: string) {
    try {
      const data = await api<any>(`/api/v1/admin/users/${encodeURIComponent(publicId)}/recovery-code`, { method: "POST" });
      setRecoveryCode(data.recovery_code || "");
    } catch (err) { setError(err instanceof Error ? err.message : "Recovery code failed"); }
  }
  async function createOrganization(event: Event) {
    event.preventDefault();
    const form = event.currentTarget as HTMLFormElement;
    const values = Object.fromEntries(new FormData(form).entries());
    try {
      const organization = await api<any>("/api/v1/organizations", { method: "POST", body: JSON.stringify(values) });
      form.reset(); setMessage("Organization created."); await loadOrganizations(); await selectOrganization(organization);
    } catch (err) { setError(err instanceof Error ? err.message : "Create failed"); }
  }
  async function addOrganizationMember(event: Event) {
    event.preventDefault();
    if (!selectedOrg) return;
    const form = event.currentTarget as HTMLFormElement;
    const values = Object.fromEntries(new FormData(form).entries());
    try {
      await api(`/api/v1/organizations/${encodeURIComponent(selectedOrg.organization_id)}/members`, {
        method: "POST", body: JSON.stringify({ user_id: Number(values.user_id), role: values.role }),
      });
      form.reset(); await selectOrganization(selectedOrg);
    } catch (err) { setError(err instanceof Error ? err.message : "Add member failed"); }
  }
  async function updateOrganizationRole(member: any, role: string) {
    if (!selectedOrg) return;
    try {
      await api(`/api/v1/organizations/${encodeURIComponent(selectedOrg.organization_id)}/members`, {
        method: "POST", body: JSON.stringify({ user_id: member.user_id, role }),
      });
      await selectOrganization(selectedOrg);
    } catch (err) { setError(err instanceof Error ? err.message : "Role update failed"); }
  }
  async function removeOrganizationMember(member: any) {
    if (!selectedOrg || !confirm(`Remove user ${member.user_id} from this organization?`)) return;
    try {
      await api(`/api/v1/organizations/${encodeURIComponent(selectedOrg.organization_id)}/members/${member.user_id}`, { method: "DELETE" });
      await selectOrganization(selectedOrg);
    } catch (err) { setError(err instanceof Error ? err.message : "Remove failed"); }
  }
  async function createHousehold(event: Event) {
    event.preventDefault();
    const form = event.currentTarget as HTMLFormElement;
    const values = Object.fromEntries(new FormData(form).entries());
    try {
      const household = await api<any>("/api/v1/family/households", { method: "POST", body: JSON.stringify(values) });
      form.reset(); setMessage("Household created."); await loadHouseholds(); await selectHousehold(household);
    } catch (err) { setError(err instanceof Error ? err.message : "Create failed"); }
  }
  async function addHouseholdMember(event: Event) {
    event.preventDefault();
    if (!selectedHousehold) return;
    const form = event.currentTarget as HTMLFormElement;
    const values = Object.fromEntries(new FormData(form).entries());
    try {
      await api(`/api/v1/family/households/${encodeURIComponent(selectedHousehold.household_id)}/members`, {
        method: "POST", body: JSON.stringify({ user_id: Number(values.user_id), role: values.role }),
      });
      form.reset(); await selectHousehold(selectedHousehold);
    } catch (err) { setError(err instanceof Error ? err.message : "Add member failed"); }
  }
  async function createNotebook(event: Event) {
    event.preventDefault();
    if (!selectedHousehold) return;
    const form = event.currentTarget as HTMLFormElement;
    const values = Object.fromEntries(new FormData(form).entries());
    try {
      await api(`/api/v1/family/households/${encodeURIComponent(selectedHousehold.household_id)}/notebooks`, {
        method: "POST", body: JSON.stringify({ title: values.title }),
      });
      form.reset(); await selectHousehold(selectedHousehold);
    } catch (err) { setError(err instanceof Error ? err.message : "Notebook failed"); }
  }

  if (!admin) return <div class="page-empty"><Icon name="permissions" size={28} /><h2>Administration</h2><p>Administrator access is required.</p></div>;

  return (
    <div class="page admin-page">
      <div class="tabs">
        {(["users", "organizations", "family"] as Tab[]).map((item) => (
          <button key={item} class={tab === item ? "active" : ""} onClick={() => setTab(item)}>{item}</button>
        ))}
      </div>
      {error && <p class="error-text">{error}</p>}
      {message && <p class="notice success">{message}</p>}
      {recoveryCode && <p class="notice success">Recovery code: <code>{recoveryCode}</code></p>}

      {tab === "users" && (
        <>
          <section class="panel">
            <header class="panel-head"><div><span class="eyebrow">Identity</span><h2>Create user</h2></div></header>
            <form class="form" onSubmit={createUser}>
              <div class="form-row">
                <label class="field grow"><span>Username</span><input name="username" required /></label>
                <label class="field grow"><span>Password</span><input name="password" type="password" minLength={8} required /></label>
                <label class="field"><span>Role</span><select name="role"><option value="user">user</option><option value="admin">admin</option></select></label>
              </div>
              <button class="btn primary" type="submit" aria-label="Add"><Icon name="plus" />Create user</button>
            </form>
          </section>
          <section class="panel">
            <header class="panel-head"><div><span class="eyebrow">Directory</span><h2>Users</h2></div><span class="count">{users.length}</span></header>
            <div class="table-wrap"><table>
              <thead><tr><th>Username</th><th>Role</th><th>Status</th><th>Public ID</th><th>Actions</th></tr></thead>
              <tbody>{users.map((item) => (
                <tr key={item.public_id}>
                  <td><strong>{item.username}</strong></td><td><span class="badge">{item.role}</span></td>
                  <td><span class={`badge ${item.status === "active" ? "ok" : "bad"}`}>{item.status}</span></td>
                  <td><code>{item.public_id.slice(0, 8)}…</code></td>
                  <td class="row-actions">
                    <button class="btn ghost" onClick={() => updateUser(item.public_id, { role: item.role === "admin" ? "user" : "admin" })}>{item.role === "admin" ? "Demote" : "Promote"}</button>
                    <button class="btn ghost" onClick={() => updateUser(item.public_id, { status: item.status === "active" ? "disabled" : "active" })}>{item.status === "active" ? "Disable" : "Enable"}</button>
                    <button class="btn ghost" onClick={() => issueRecovery(item.public_id)}>Recovery</button>
                    <button class="btn ghost danger" onClick={() => deleteUser(item.public_id)}>Delete</button>
                  </td>
                </tr>
              ))}</tbody>
            </table></div>
          </section>
        </>
      )}

      {tab === "organizations" && (
        <div class="grid two">
          <section class="panel">
            <header class="panel-head"><div><span class="eyebrow">Teams</span><h2>Organizations</h2></div></header>
            <form class="form" onSubmit={createOrganization}>
              <div class="form-row">
                <label class="field grow"><span>Name</span><input name="name" required /></label>
                <label class="field grow"><span>Slug</span><input name="slug" placeholder="team" /></label>
              </div>
              <button class="btn primary" type="submit" aria-label="Add"><Icon name="plus" />Create organization</button>
            </form>
            <div class="stack">{organizations.map((organization) => (
              <button class={`list-card ${selectedOrg?.organization_id === organization.organization_id ? "active" : ""}`} key={organization.organization_id} onClick={() => selectOrganization(organization)}>
                <Icon name="agents" /><span class="grow"><strong>{organization.name}</strong><small>{organization.slug}</small></span>
              </button>
            ))}{!organizations.length && <p class="empty">No organizations yet.</p>}</div>
          </section>
          <section class="panel">
            <header class="panel-head"><div><span class="eyebrow">{selectedOrg?.name || "Organization"}</span><h2>Members</h2></div><span class="count">{orgMembers.length}</span></header>
            {selectedOrg && (
              <form class="form" onSubmit={addOrganizationMember}>
                <div class="form-row">
                  <label class="field grow"><span>User ID</span><input name="user_id" type="number" min="1" required /></label>
                  <label class="field"><span>Role</span><select name="role"><option value="member">member</option><option value="admin">admin</option><option value="owner">owner</option></select></label>
                </div>
                <button class="btn ghost" type="submit">Add member</button>
              </form>
            )}
            <div class="stack">{orgMembers.map((member) => (
              <div class="kv" key={member.user_id}><span>User {member.user_id}</span>
                <select value={member.role} onChange={(e) => updateOrganizationRole(member, (e.target as HTMLSelectElement).value)}>
                  <option value="member">member</option><option value="admin">admin</option><option value="owner">owner</option>
                </select>
                <button class="icon-btn tiny" onClick={() => removeOrganizationMember(member)}><Icon name="trash" size={14} /></button>
              </div>
            ))}</div>
          </section>
        </div>
      )}

      {tab === "family" && (
        <div class="grid two">
          <section class="panel">
            <header class="panel-head"><div><span class="eyebrow">Household</span><h2>Families</h2></div></header>
            <form class="form" onSubmit={createHousehold}>
              <label class="field"><span>Name</span><input name="name" required /></label>
              <button class="btn primary" type="submit" aria-label="Add"><Icon name="plus" />Create household</button>
            </form>
            <div class="stack">{households.map((household) => (
              <button class={`list-card ${selectedHousehold?.household_id === household.household_id ? "active" : ""}`} key={household.household_id} onClick={() => selectHousehold(household)}>
                <Icon name="agents" /><span class="grow"><strong>{household.name}</strong><small>{household.household_id.slice(0, 8)}</small></span>
              </button>
            ))}{!households.length && <p class="empty">No households yet.</p>}</div>
          </section>
          <section class="panel">
            <header class="panel-head"><div><span class="eyebrow">{selectedHousehold?.name || "Household"}</span><h2>Members and notebooks</h2></div></header>
            {selectedHousehold && (
              <>
                <form class="form" onSubmit={addHouseholdMember}>
                  <div class="form-row">
                    <label class="field grow"><span>User ID</span><input name="user_id" type="number" min="1" required /></label>
                    <label class="field"><span>Role</span><select name="role"><option value="adult">adult</option><option value="admin">admin</option><option value="child">child</option><option value="guest">guest</option></select></label>
                  </div>
                  <button class="btn ghost" type="submit">Add member</button>
                </form>
                <form class="inline-form" onSubmit={createNotebook}>
                  <input name="title" placeholder="Notebook title" required />
                  <button class="btn ghost" type="submit" aria-label="Add"><Icon name="plus" />Notebook</button>
                </form>
              </>
            )}
            <div class="stack">{householdMembers.map((member) => (
              <div class="kv" key={member.user_id}><span>User {member.user_id}</span><span class="badge">{member.role}</span></div>
            ))}</div>
            <div class="section-head"><h3>Notebooks</h3><span>{notebooks.length}</span></div>
            <div class="stack">{notebooks.map((notebook) => (
              <div class="kv" key={notebook.notebook_id}><span>{notebook.title}</span><code>{notebook.notebook_id.slice(0, 8)}</code></div>
            ))}</div>
          </section>
        </div>
      )}
    </div>
  );
}
