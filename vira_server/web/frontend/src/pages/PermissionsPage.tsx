import { useEffect, useState } from "preact/hooks";
import { api } from "../api";
import { Icon } from "../components/Icon";
import type { PermissionGrant, Principal } from "../types";

type Tab = "grants" | "approvals" | "policy" | "check";

export function PermissionsPage({ user }: { user: Principal }) {
  const [tab, setTab] = useState<Tab>("grants");
  const [grants, setGrants] = useState<PermissionGrant[]>([]);
  const [approvals, setApprovals] = useState<any[]>([]);
  const [rules, setRules] = useState<any[]>([]);
  const [decision, setDecision] = useState<any>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [showRevoked, setShowRevoked] = useState(false);
  const admin = user.roles.includes("admin");

  async function load() {
    setError("");
    try {
      if (tab === "grants") {
        const query = new URLSearchParams({ include_revoked: showRevoked ? "true" : "false" });
        if (admin) query.set("all", "true");
        const data = await api<{ grants: PermissionGrant[] }>(`/api/v1/permissions?${query}`);
        setGrants(data.grants || []);
      } else if (tab === "approvals") {
        const data = await api<any>("/api/v1/approvals?status=pending");
        setApprovals(data.approvals || []);
      } else if (tab === "policy") {
        setRules(await api<any[]>("/api/v1/policy/rules"));
      }
    } catch (err) { setError(err instanceof Error ? err.message : "Load failed"); }
  }
  useEffect(() => { load(); }, [tab, showRevoked]);

  async function revoke(grant: PermissionGrant) {
    if (!confirm(`Revoke ${grant.capability} access to ${grant.resource_pattern}?`)) return;
    try {
      await api(`/api/v1/permissions/${encodeURIComponent(grant.id)}`, { method: "DELETE" });
      setNotice("Permission revoked."); await load();
    } catch (err) { setError(err instanceof Error ? err.message : "Revoke failed"); }
  }
  async function decide(approval: any, approved: boolean) {
    try {
      await api(`/api/v1/approvals/${encodeURIComponent(approval.approval_id || approval.id)}/${approved ? "approve" : "deny"}`, { method: "POST" });
      setNotice(approved ? "Approval granted." : "Approval denied."); await load();
    } catch (err) { setError(err instanceof Error ? err.message : "Decision failed"); }
  }
  async function addRule(event: Event) {
    event.preventDefault();
    const form = event.currentTarget as HTMLFormElement;
    const values = Object.fromEntries(new FormData(form).entries());
    try {
      await api("/api/v1/policy/rules", { method: "POST", body: JSON.stringify(values) });
      form.reset(); setNotice("Policy rule added."); await load();
    } catch (err) { setError(err instanceof Error ? err.message : "Rule failed"); }
  }
  async function deleteRule(id: string) {
    if (!confirm(`Delete rule ${id}?`)) return;
    try {
      await api(`/api/v1/policy/rules/${encodeURIComponent(id)}`, { method: "DELETE" });
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "Delete failed"); }
  }
  async function checkPolicy(event: Event) {
    event.preventDefault();
    const form = event.currentTarget as HTMLFormElement;
    const values = Object.fromEntries(new FormData(form).entries());
    try {
      setDecision(await api<any>("/api/v1/policy/check", {
        method: "POST", body: JSON.stringify(values),
      }));
    } catch (err) { setError(err instanceof Error ? err.message : "Policy check failed"); }
  }

  return (
    <div class="page permissions-page">
      <div class="tabs">
        {(["grants", "approvals", "policy", "check"] as Tab[]).map((item) => (
          <button key={item} class={tab === item ? "active" : ""} onClick={() => setTab(item)}>{item}</button>
        ))}
      </div>
      {error && <p class="error-text">{error}</p>}
      {notice && <p class="notice success">{notice}</p>}

      {tab === "grants" && (
        <>
          <div class="toolbar">
            <button class="btn ghost" onClick={load} aria-label="Refresh"><Icon name="refresh" />Refresh</button>
            <label class="check-row"><input type="checkbox" checked={showRevoked}
              onChange={(event) => setShowRevoked((event.target as HTMLInputElement).checked)} /><span>Show revoked</span></label>
            <span class="count">{grants.length} grants</span>
          </div>
          <section class="panel">
            <header class="panel-head"><div><span class="eyebrow">Scoped access</span><h2>Permission grants</h2></div></header>
            <div class="table-wrap"><table>
              <thead><tr><th>Capability</th><th>Resource</th><th>Scope</th><th>Expires</th><th>Status</th><th></th></tr></thead>
              <tbody>{grants.map((grant) => (
                <tr key={grant.id}>
                  <td><code>{grant.capability}</code></td><td><code>{grant.resource_pattern}</code></td>
                  <td>{grant.temporal_scope}</td><td>{grant.expires_at ? new Date(grant.expires_at).toLocaleString() : "—"}</td>
                  <td><span class="badge">{grant.revoked_at ? "revoked" : "active"}</span></td>
                  <td>{!grant.revoked_at && <button class="btn ghost danger" onClick={() => revoke(grant)}>Revoke</button>}</td>
                </tr>
              ))}</tbody>
            </table>{!grants.length && <p class="empty">No grants yet.</p>}</div>
          </section>
        </>
      )}

      {tab === "approvals" && (
        <section class="panel">
          <header class="panel-head"><div><span class="eyebrow">Queue</span><h2>Pending approvals</h2></div><span class="count">{approvals.length}</span></header>
          <div class="stack">{approvals.map((approval) => (
            <article class="item-card" key={approval.approval_id || approval.id}>
              <div class="item-head"><strong>{approval.action || approval.capability}</strong><span class="badge">{approval.status}</span></div>
              <p><code>{approval.resource}</code></p>
              <div class="row-actions">
                <button class="btn ghost" onClick={() => decide(approval, true)}>Approve</button>
                <button class="btn ghost danger" onClick={() => decide(approval, false)}>Deny</button>
              </div>
            </article>
          ))}{!approvals.length && <p class="empty">No pending approvals.</p>}</div>
        </section>
      )}

      {tab === "policy" && (
        <>
          <section class="panel">
            <header class="panel-head"><div><span class="eyebrow">Rules</span><h2>Policy rules</h2></div><span class="count">{rules.length}</span></header>
            <form class="form" onSubmit={addRule}>
              <div class="form-row">
                <label class="field grow"><span>Rule ID</span><input name="rule_id" required /></label>
                <label class="field"><span>Effect</span><select name="effect"><option value="allow">allow</option><option value="ask">ask</option><option value="deny">deny</option></select></label>
                <label class="field grow"><span>Capability</span><input name="capability" required placeholder="tool.execute" /></label>
                <label class="field grow"><span>Resource glob</span><input name="resource_pattern" value="*" required /></label>
              </div>
              <button class="btn primary" type="submit">Add rule</button>
            </form>
            <div class="table-wrap"><table>
              <thead><tr><th>Rule</th><th>Effect</th><th>Capability</th><th>Resource</th><th></th></tr></thead>
              <tbody>{rules.map((rule) => (
                <tr key={rule.rule_id}><td><code>{rule.rule_id}</code></td><td><span class={`badge ${rule.effect === "deny" ? "bad" : rule.effect === "ask" ? "warn" : "ok"}`}>{rule.effect}</span></td>
                  <td>{rule.capability}</td><td><code>{rule.resource_pattern}</code></td>
                  <td><button class="btn ghost danger" onClick={() => deleteRule(rule.rule_id)}>Delete</button></td></tr>
              ))}</tbody>
            </table></div>
          </section>
        </>
      )}

      {tab === "check" && (
        <section class="panel">
          <header class="panel-head"><div><span class="eyebrow">Explain</span><h2>Policy check</h2></div></header>
          <form class="form" onSubmit={checkPolicy}>
            <div class="form-row">
              <label class="field grow"><span>Action</span><input name="action" value="execute" required /></label>
              <label class="field grow"><span>Capability</span><input name="capability" value="tool.execute" required /></label>
              <label class="field grow"><span>Resource</span><input name="resource" value="core.echo" required /></label>
            </div>
            <button class="btn primary" type="submit">Check policy</button>
          </form>
          {decision && <div class="kv-grid">
            <div><span>Decision</span><strong class={`badge ${decision.decision === "allow" ? "ok" : decision.decision === "deny" ? "bad" : "warn"}`}>{decision.decision}</strong></div>
            <div><span>Rule</span><strong>{decision.rule_id || "—"}</strong></div>
            <div><span>Reason</span><strong>{decision.reason}</strong></div>
          </div>}
        </section>
      )}
    </div>
  );
}
