import { useEffect, useState } from "preact/hooks";
import { api } from "../api";
import { Icon } from "../components/Icon";
import type { Principal } from "../types";

const TABS = ["mcp", "plugins", "artifacts", "usage", "updates"] as const;

export function IntegrationsPage({ user }: { user: Principal }) {
  const [tab, setTab] = useState<(typeof TABS)[number]>("mcp");
  const [servers, setServers] = useState<any[]>([]);
  const [mcpTools, setMcpTools] = useState<any[]>([]);
  const [plugins, setPlugins] = useState<any[]>([]);
  const [artifacts, setArtifacts] = useState<any[]>([]);
  const [usage, setUsage] = useState<any[]>([]);
  const [updates, setUpdates] = useState<any>(null);
  const [selectedServer, setSelectedServer] = useState<any>(null);
  const [policies, setPolicies] = useState<any[]>([]);
  const [serverName, setServerName] = useState("");
  const [serverCommand, setServerCommand] = useState("");
  const [serverArgs, setServerArgs] = useState("");
  const [policySubject, setPolicySubject] = useState("*");
  const [artifactName, setArtifactName] = useState("");
  const [artifactKind, setArtifactKind] = useState("prompt");
  const [artifactSpec, setArtifactSpec] = useState('{"template":"Hello {{name}}"}');
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [artifactPayload, setArtifactPayload] = useState('{"name":"Ada"}');
  const [pluginName, setPluginName] = useState("");
  const [pluginVersion, setPluginVersion] = useState("1.0.0");
  const [pluginEntrypoint, setPluginEntrypoint] = useState("");
  const [pluginPermissions, setPluginPermissions] = useState("tools.register");
  const admin = user.roles.includes("admin");

  async function load() {
    setError("");
    try {
      const [s, mt, p, a, u, up] = await Promise.allSettled([
        api<any>("/api/v1/mcp/servers"),
        api<any>("/api/v1/mcp/tools"),
        api<any>("/api/v1/plugins"),
        api<any>("/api/v1/generated"),
        api<any>("/api/v1/llm/usage"),
        api<any>("/api/v1/updates"),
      ]);
      setServers(s.status === "fulfilled" ? s.value : []);
      setMcpTools(mt.status === "fulfilled" ? mt.value : []);
      setPlugins(p.status === "fulfilled" ? p.value : []);
      setArtifacts(a.status === "fulfilled" ? a.value : []);
      setUsage(u.status === "fulfilled" ? u.value : []);
      setUpdates(up.status === "fulfilled" ? up.value : null);
    } catch (err) { setError(err instanceof Error ? err.message : "Load failed"); }
  }
  useEffect(() => { load(); }, [tab]);

  async function connect(server: any) {
    await api(`/api/v1/mcp/servers/${encodeURIComponent(server.server_id)}/connect`, { method: "POST" }).catch((err) => setError(err.message));
    await load();
  }
  async function togglePlugin(plugin: any) {
    await api(`/api/v1/plugins/${encodeURIComponent(plugin.plugin_id)}/enable?enabled=${plugin.enabled ? "false" : "true"}`, { method: "POST" }).catch((err) => setError(err.message));
    await load();
  }
  async function approveArtifact(artifact: any) {
    await api(`/api/v1/generated/${encodeURIComponent(artifact.artifact_id)}/approve?enable=true`, { method: "POST" }).catch((err) => setError(err.message));
    await load();
  }
  async function selectServer(server: any) {
    setSelectedServer(server);
    try {
      const data = await api<any[]>(`/api/v1/mcp/servers/${encodeURIComponent(server.server_id)}/policies`);
      setPolicies(data || []);
    } catch { setPolicies([]); }
  }
  async function createServer(event: Event) {
    event.preventDefault();
    if (!admin || !serverName.trim() || !serverCommand.trim()) return;
    try {
      const server = await api<any>("/api/v1/mcp/servers", {
        method: "POST",
        body: JSON.stringify({
          name: serverName.trim(),
          transport: "stdio",
          command: serverCommand.trim(),
          args: serverArgs.trim() ? serverArgs.split(/\s+/) : [],
        }),
      });
      setServerName(""); setServerCommand(""); setServerArgs("");
      await load(); await connect(server);
    } catch (err: any) { setError(err.message); }
  }
  async function addPolicy(event: Event) {
    event.preventDefault();
    if (!selectedServer) return;
    try {
      await api(`/api/v1/mcp/servers/${encodeURIComponent(selectedServer.server_id)}/policies`, {
        method: "POST",
        body: JSON.stringify({ subject_type: "default", subject_id: policySubject, allowed: true }),
      });
      await selectServer(selectedServer);
    } catch (err: any) { setError(err.message); }
  }
  async function deleteServer(server: any) {
    if (!confirm(`Delete MCP server ${server.name}?`)) return;
    try {
      await api(`/api/v1/mcp/servers/${encodeURIComponent(server.server_id)}`, { method: "DELETE" });
      setSelectedServer(null); setPolicies([]); setNotice("MCP server deleted."); await load();
    } catch (err: any) { setError(err.message); }
  }
  async function refreshServer(server: any) {
    try {
      await api(`/api/v1/mcp/servers/${encodeURIComponent(server.server_id)}/refresh`, { method: "POST" });
      setNotice("MCP server refreshed."); await load();
    } catch (err: any) { setError(err.message); }
  }
  async function deletePolicy(policy: any) {
    if (!selectedServer) return;
    try {
      await api(`/api/v1/mcp/servers/${encodeURIComponent(selectedServer.server_id)}/policies/${encodeURIComponent(policy.policy_id)}`, { method: "DELETE" });
      await selectServer(selectedServer);
    } catch (err: any) { setError(err.message); }
  }
  async function registerPlugin(event: Event) {
    event.preventDefault();
    try {
      await api("/api/v1/plugins", { method: "POST", body: JSON.stringify({
        name: pluginName, version: pluginVersion, entrypoint: pluginEntrypoint,
        permissions: pluginPermissions.split(",").map((item) => item.trim()).filter(Boolean),
      }) });
      setPluginName(""); setPluginEntrypoint(""); setNotice("Plugin registered."); await load();
    } catch (err: any) { setError(err.message); }
  }
  async function executeArtifact(artifact: any) {
    try {
      const payload = JSON.parse(artifactPayload || "{}");
      const result = await api<any>(`/api/v1/generated/${encodeURIComponent(artifact.artifact_id)}/execute`, {
        method: "POST", body: JSON.stringify({ payload }),
      });
      setNotice(`Artifact result: ${JSON.stringify(result.output || result)}`);
    } catch (err: any) { setError(err.message); }
  }
  async function createArtifact(event: Event) {
    event.preventDefault();
    if (!admin || !artifactName.trim()) return;
    try {
      let spec = {};
      try { spec = JSON.parse(artifactSpec || "{}"); } catch { throw new Error("Spec must be valid JSON"); }
      await api("/api/v1/generated", {
        method: "POST",
        body: JSON.stringify({ name: artifactName.trim(), kind: artifactKind, spec }),
      });
      setArtifactName(""); await load();
    } catch (err: any) { setError(err.message); }
  }
  async function checkUpdates() {
    setUpdates(await api("/api/v1/updates/check", { method: "POST" }).catch((err) => { setError(err.message); return null; }));
  }

  return (
    <div class="page integrations-page">
      <div class="tabs">
        {TABS.map((item) => <button key={item} class={tab === item ? "active" : ""} onClick={() => setTab(item)}>{item}</button>)}
      </div>
      <div class="toolbar"><button class="btn ghost" onClick={load} aria-label="Refresh"><Icon name="refresh" />Refresh</button></div>
      {error && <p class="error-text">{error}</p>}
      {notice && <p class="notice success">{notice}</p>}

      {tab === "mcp" && (
        <div class="grid two">
          <section class="panel">
            <header class="panel-head"><div><span class="eyebrow">Servers</span><h2>MCP registry</h2></div><span class="count">{servers.length}</span></header>
            {!admin && <p class="hint">MCP server configuration is administrator-only. The tool catalog stays available below.</p>}
            {admin && (
              <form class="stack" onSubmit={createServer}>
                <input placeholder="Server name" value={serverName} onInput={(e) => setServerName((e.target as HTMLInputElement).value)} />
                <input placeholder="Command, e.g. python" value={serverCommand} onInput={(e) => setServerCommand((e.target as HTMLInputElement).value)} />
                <input placeholder="Arguments, e.g. -m package.server" value={serverArgs} onInput={(e) => setServerArgs((e.target as HTMLInputElement).value)} />
                <button class="btn primary" type="submit" aria-label="Add"><Icon name="plus" />Add MCP server</button>
              </form>
            )}
            <div class="stack">
              {servers.map((server) => (
                <article class={`item-card ${selectedServer?.server_id === server.server_id ? "active" : ""}`} key={server.server_id} onClick={() => selectServer(server)}>
                  <div class="item-head"><strong>{server.name}</strong><span class={`badge ${server.status === "connected" ? "ok" : server.status === "error" ? "bad" : ""}`}>{server.status}</span></div>
                  <p><code>{server.transport}</code> {server.command || server.url || ""}</p>
                  {admin && <div class="row-actions" onClick={(e) => e.stopPropagation()}>
                    <button class="btn ghost" onClick={() => connect(server)}>Connect</button>
                    <button class="btn ghost" onClick={() => refreshServer(server)}>Refresh</button>
                    <button class="btn ghost danger" onClick={() => deleteServer(server)}>Delete</button>
                  </div>}
                </article>
              ))}
              {!servers.length && <p class="empty">No MCP servers registered.</p>}
            </div>
            {selectedServer && (
              <div class="section">
                <div class="section-head"><h3>Policies · {selectedServer.name}</h3><span>{policies.length}</span></div>
                <form class="inline-form" onSubmit={addPolicy}>
                  <input placeholder="Subject (default *)" value={policySubject} onInput={(e) => setPolicySubject((e.target as HTMLInputElement).value)} />
                  <button class="btn ghost" type="submit">Allow all tools</button>
                </form>
                <div class="stack">{policies.map((policy) => (
                  <article class="item-card" key={policy.policy_id}>
                    <div class="item-head"><strong>{policy.subject_type}:{policy.subject_id}</strong><span class={`badge ${policy.allowed ? "ok" : "bad"}`}>{policy.allowed ? "allow" : "deny"}</span>
                      <button class="icon-btn tiny" onClick={() => deletePolicy(policy)}><Icon name="trash" size={14} /></button></div>
                  </article>
                ))}</div>
              </div>
            )}
          </section>
          <section class="panel">
            <header class="panel-head"><div><span class="eyebrow">Catalog</span><h2>MCP tools</h2></div><span class="count">{mcpTools.length}</span></header>
            <div class="table-wrap"><table>
              <thead><tr><th>Tool</th><th>Server</th><th>Schema</th></tr></thead>
              <tbody>{mcpTools.map((tool) => (
                <tr key={tool.qualified_name}><td><code>{tool.qualified_name}</code></td><td>{tool.server_name}</td>
                  <td>{Object.keys(tool.input_schema?.properties || {}).length} fields</td></tr>
              ))}</tbody>
            </table></div>
          </section>
        </div>
      )}

      {tab === "plugins" && (
        <section class="panel">
          <header class="panel-head"><div><span class="eyebrow">Extensions</span><h2>Plugins</h2></div><span class="count">{plugins.length}</span></header>
          {admin && <form class="form" onSubmit={registerPlugin}>
            <div class="form-row">
              <label class="field grow"><span>Name</span><input value={pluginName} onInput={(e) => setPluginName((e.target as HTMLInputElement).value)} required /></label>
              <label class="field grow"><span>Version</span><input value={pluginVersion} onInput={(e) => setPluginVersion((e.target as HTMLInputElement).value)} /></label>
              <label class="field grow"><span>Entrypoint</span><input value={pluginEntrypoint} onInput={(e) => setPluginEntrypoint((e.target as HTMLInputElement).value)} placeholder="module:Plugin" required /></label>
            </div>
            <label class="field"><span>Permissions</span><input value={pluginPermissions} onInput={(e) => setPluginPermissions((e.target as HTMLInputElement).value)} /></label>
            <button class="btn primary" type="submit">Register plugin</button>
          </form>}
          <div class="stack">
            {plugins.map((plugin) => (
              <article class="item-card" key={plugin.plugin_id}>
                <div class="item-head"><strong>{plugin.name}</strong><span class={`badge ${plugin.status === "active" ? "ok" : plugin.status === "error" ? "bad" : ""}`}>{plugin.status}</span></div>
                <p><code>{plugin.version}</code> · {plugin.entrypoint}</p>
                <p>{plugin.permissions?.join(", ") || "no permissions"}</p>
                {plugin.last_error && <p class="error-text">{plugin.last_error}</p>}
                {admin && <button class="btn ghost" onClick={() => togglePlugin(plugin)}>{plugin.enabled ? "Disable" : "Enable"}</button>}
              </article>
            ))}
            {!plugins.length && <p class="empty">No plugins registered.</p>}
          </div>
        </section>
      )}

      {tab === "artifacts" && (
        <section class="panel">
          <header class="panel-head"><div><span class="eyebrow">Generated</span><h2>Artifacts</h2></div><span class="count">{artifacts.length}</span></header>
          {admin && (
            <form class="stack" onSubmit={createArtifact}>
              <input placeholder="Artifact name" value={artifactName} onInput={(e) => setArtifactName((e.target as HTMLInputElement).value)} />
              <select value={artifactKind} onChange={(e) => setArtifactKind((e.target as HTMLSelectElement).value)}>
                <option value="prompt">prompt</option><option value="tool">tool</option><option value="agent">agent</option>
              </select>
              <textarea class="editor compact" value={artifactSpec} onInput={(e) => setArtifactSpec((e.target as HTMLTextAreaElement).value)} />
              <button class="btn primary" type="submit" aria-label="Add"><Icon name="plus" />Create artifact</button>
            </form>
          )}
          <div class="stack">
            <label class="field"><span>Execution payload JSON</span><textarea class="editor compact" value={artifactPayload} onInput={(e) => setArtifactPayload((e.target as HTMLTextAreaElement).value)} /></label>
            {artifacts.map((artifact) => (
              <article class="item-card" key={artifact.artifact_id}>
                <div class="item-head"><strong>{artifact.name}</strong><span class={`badge ${artifact.status === "enabled" ? "ok" : ""}`}>{artifact.status}</span></div>
                <p><code>{artifact.kind}</code></p>
                {admin && artifact.status === "proposed" && <button class="btn ghost" onClick={() => approveArtifact(artifact)}>Approve and enable</button>}
                {admin && artifact.status !== "proposed" && <button class="btn ghost" onClick={() => executeArtifact(artifact)}>Execute</button>}
              </article>
            ))}
            {!artifacts.length && <p class="empty">No generated artifacts.</p>}
          </div>
        </section>
      )}

      {tab === "usage" && (
        <section class="panel">
          <header class="panel-head"><div><span class="eyebrow">Model spend</span><h2>LLM usage</h2></div></header>
          <div class="table-wrap"><table>
            <thead><tr><th>Provider</th><th>Model</th><th>Calls</th><th>Input tokens</th><th>Output tokens</th></tr></thead>
            <tbody>{usage.map((item, index) => (
              <tr key={index}><td>{item.provider}</td><td>{item.model}</td><td>{item.calls}</td><td>{item.input_tokens}</td><td>{item.output_tokens}</td></tr>
            ))}</tbody>
          </table></div>
        </section>
      )}

      {tab === "updates" && (
        <section class="panel">
          <header class="panel-head"><div><span class="eyebrow">Release</span><h2>Update status</h2></div>
            <button class="btn ghost" onClick={checkUpdates}>Check now</button></header>
          {updates ? (
            <div class="kv-grid">
              <div><span>Current</span><strong>{updates.current_version || "—"}</strong></div>
              <div><span>Latest</span><strong>{updates.latest_version || "—"}</strong></div>
              <div><span>Available</span><strong>{updates.update_available ? "Yes" : "No"}</strong></div>
              <div><span>Checked</span><strong>{updates.checked_at ? new Date(updates.checked_at).toLocaleString() : "—"}</strong></div>
            </div>
          ) : <p class="empty">No update information yet.</p>}
        </section>
      )}
    </div>
  );
}
