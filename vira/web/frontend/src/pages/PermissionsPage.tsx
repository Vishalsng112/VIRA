import { useEffect, useState } from "preact/hooks";
import { api, ApiError } from "../api";
import { Icon } from "../components/Icon";
import type { PermissionGrant, Principal } from "../types";

function grantStatus(grant: PermissionGrant): string {
  if (grant.revoked_at) return "revoked";
  if (grant.expires_at && new Date(grant.expires_at) < new Date()) return "expired";
  return "active";
}

function scopeLabel(grant: PermissionGrant): string {
  const scope = grant.temporal_scope;
  if (scope === "persistent") return "always";
  if (!grant.scope_id) return scope;
  return `${scope}:${grant.scope_id.slice(0, 8)}…`;
}

export function PermissionsPage({ user }: { user: Principal }) {
  const [grants, setGrants] = useState<PermissionGrant[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [showRevoked, setShowRevoked] = useState(false);
  const admin = user.roles.includes("admin");

  async function load() {
    setError("");
    try {
      const query = new URLSearchParams({
        include_revoked: showRevoked ? "true" : "false",
      });
      if (admin) query.set("all", "true");
      const data = await api<{ grants: PermissionGrant[] }>(
        `/api/v1/permissions?${query.toString()}`);
      setGrants(data.grants || []);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load grants");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { load(); }, [showRevoked]);

  async function revoke(grant: PermissionGrant) {
    if (!confirm(`Revoke ${grant.capability} access to ${grant.resource_pattern}?`)) return;
    setError(""); setNotice("");
    try {
      await api(`/api/v1/permissions/${encodeURIComponent(grant.id)}`, {
        method: "DELETE",
      });
      setNotice("Permission revoked.");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Revoke failed");
    }
  }

  return (
    <div class="page permissions-page">
      <div class="toolbar">
        <button class="btn ghost" onClick={load}><Icon name="refresh" />Refresh</button>
        <label class="check-row">
          <input type="checkbox" checked={showRevoked}
            onChange={(event) => setShowRevoked((event.target as HTMLInputElement).checked)} />
          <span>Show revoked</span>
        </label>
        <span class="count">{grants.length} grants</span>
      </div>
      {error && <p class="error-text">{error}</p>}
      {notice && <p class="notice success">{notice}</p>}

      <section class="panel">
        <header class="panel-head">
          <div><span class="eyebrow">Scoped access</span><h2>Permission grants</h2></div>
        </header>
        {loading ? <p class="empty">Loading grants…</p> : (
          <div class="table-wrap">
            <table>
              <thead><tr>
                <th>Capability</th><th>Action</th><th>Resource</th>
                <th>Environment</th><th>Scope</th><th>Agent</th><th>Delegated</th>
                <th>Uses</th><th>Expires</th><th>Status</th><th></th>
              </tr></thead>
              <tbody>
                {grants.map((grant) => {
                  const status = grantStatus(grant);
                  return (
                    <tr key={grant.id}>
                      <td><code>{grant.capability}</code></td>
                      <td>{grant.action}</td>
                      <td><code class="grant-resource">{grant.resource_pattern}</code></td>
                      <td><span class="badge">{grant.environment}</span></td>
                      <td>{scopeLabel(grant)}</td>
                      <td><code>{grant.agent_scope}</code></td>
                      <td><span class={`badge ${grant.delegate ? "ok" : ""}`}>{grant.delegate ? "yes" : "no"}</span></td>
                      <td>{grant.used_count ?? 0}{grant.max_uses != null ? ` / ${grant.max_uses}` : ""}</td>
                      <td>{grant.expires_at ? new Date(grant.expires_at).toLocaleString() : "—"}</td>
                      <td><span class={`badge ${status === "active" ? "ok" : status === "revoked" ? "bad" : ""}`}>{status}</span></td>
                      <td>{!grant.revoked_at && (
                        <button class="btn ghost danger" onClick={() => revoke(grant)}>Revoke</button>
                      )}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {!grants.length && <p class="empty">No permission grants yet.</p>}
          </div>
        )}
      </section>
    </div>
  );
}
