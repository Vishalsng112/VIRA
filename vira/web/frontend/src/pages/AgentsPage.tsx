import { useEffect, useState } from "preact/hooks";
import { api, ApiError } from "../api";
import { Icon } from "../components/Icon";
import type { Principal } from "../types";

interface AgentRow {
  agent_id: string; name: string; version: string; description: string;
  module: string; class_name: string; enabled: boolean;
  config: Record<string, any>; capabilities?: any[]; subscribed_events?: string[];
}
interface VersionRow {
  revision: number; version: string; checksum: string; source: string; created_at: string;
  payload?: { config?: Record<string, any>; name?: string };
}

function diffLines(before: string, after: string) {
  const a = (before || "").split("\n"); const b = (after || "").split("\n");
  const table = Array.from({ length: a.length + 1 }, () => new Uint16Array(b.length + 1));
  for (let i = a.length - 1; i >= 0; i -= 1) for (let j = b.length - 1; j >= 0; j -= 1)
    table[i][j] = a[i] === b[j] ? table[i + 1][j + 1] + 1 : Math.max(table[i + 1][j], table[i][j + 1]);
  const out: { type: string; text: string }[] = [];
  let i = 0, j = 0;
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) { out.push({ type: "same", text: a[i] }); i += 1; j += 1; }
    else if (table[i + 1][j] >= table[i][j + 1]) { out.push({ type: "del", text: a[i] }); i += 1; }
    else { out.push({ type: "add", text: b[j] }); j += 1; }
  }
  while (i < a.length) out.push({ type: "del", text: a[i++] });
  while (j < b.length) out.push({ type: "add", text: b[j++] });
  return out;
}

export function AgentsPage({ user }: { user: Principal }) {
  const [agents, setAgents] = useState<AgentRow[]>([]);
  const [selected, setSelected] = useState<string>("");
  const [agent, setAgent] = useState<AgentRow | null>(null);
  const [versions, setVersions] = useState<VersionRow[]>([]);
  const [revision, setRevision] = useState<number | null>(null);
  const [prompt, setPrompt] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const admin = user.roles.includes("admin");

  async function loadAgents() {
    try {
      const data = await api<{ agents: AgentRow[] }>("/api/v1/agents");
      setAgents(data.agents || []);
      if (!selected && data.agents?.length) selectAgent(data.agents[0].agent_id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load agents");
    }
  }

  async function selectAgent(id: string) {
    setSelected(id); setRevision(null); setNotice("");
    try {
      const data = await api<{ agent: AgentRow }>(`/api/v1/agents/${encodeURIComponent(id)}`);
      setAgent(data.agent); setPrompt(String(data.agent.config?.system_prompt || ""));
      const history = await api<{ versions: VersionRow[] }>(`/api/v1/agents/${encodeURIComponent(id)}/versions?include_payload=true&limit=50`);
      setVersions(history.versions || []);
    } catch (err) { setError(err instanceof ApiError ? err.message : "Could not load agent"); }
  }

  useEffect(() => { if (admin) loadAgents(); }, [admin]);

  async function savePrompt() {
    if (!agent) return;
    setNotice("");
    try {
      const payload = {
        name: agent.name, version: agent.version, module: agent.module,
        class_name: agent.class_name, description: agent.description,
        capabilities: agent.capabilities || [], subscribed_events: agent.subscribed_events || [],
        config: { ...agent.config, system_prompt: prompt }, enabled: agent.enabled,
      };
      await api(`/api/v1/agents/${encodeURIComponent(agent.agent_id)}`, { method: "PUT", body: JSON.stringify(payload) });
      setNotice("Saved. The live agent was reloaded.");
      await selectAgent(agent.agent_id);
    } catch (err) { setError(err instanceof ApiError ? err.message : "Save failed"); }
  }

  async function restore(version: number) {
    if (!agent || !confirm(`Restore revision ${version}?`)) return;
    try {
      await api(`/api/v1/agents/${encodeURIComponent(agent.agent_id)}/versions/${version}/activate`, { method: "POST" });
      setNotice(`Restored revision ${version}.`);
      await selectAgent(agent.agent_id);
    } catch (err) { setError(err instanceof ApiError ? err.message : "Restore failed"); }
  }

  if (!admin) return <div class="page-empty"><Icon name="agents" size={28} /><h2>Agent administration</h2><p>Administrator access is required.</p></div>;

  const selectedVersion = versions.find((item) => item.revision === revision);
  const livePrompt = String(agent?.config?.system_prompt || "");
  const savedPrompt = String(selectedVersion?.payload?.config?.system_prompt || "");

  return (
    <div class="two-col">
      <section class="panel">
        <header class="panel-head"><div><span class="eyebrow">Registry</span><h2>Agents</h2></div><span class="count">{agents.length}</span></header>
        <div class="stack">
          {agents.map((item) => (
            <button key={item.agent_id} class={`list-card ${selected === item.agent_id ? "active" : ""}`} onClick={() => selectAgent(item.agent_id)}>
              <span class="avatar">{item.name.charAt(0)}</span>
              <span class="grow"><strong>{item.name}</strong><small>{item.agent_id} · v{item.version}</small></span>
              <span class={`badge ${item.enabled ? "ok" : ""}`}>{item.enabled ? "Enabled" : "Disabled"}</span>
            </button>
          ))}
          {!agents.length && <p class="empty">No persisted agents.</p>}
        </div>
      </section>
      <section class="panel">
        {agent ? (
          <>
            <header class="panel-head"><div><span class="eyebrow">Definition</span><h2>{agent.name}</h2></div><span class="badge">{agent.class_name}</span></header>
            {error && <p class="error-text">{error}</p>}
            {notice && <p class="notice success">{notice}</p>}
            <label class="field"><span>System prompt</span>
              <textarea class="prompt-editor" rows={10} value={prompt} onInput={(event) => setPrompt((event.target as HTMLTextAreaElement).value)} />
            </label>
            <div class="row-actions"><button class="btn primary" onClick={savePrompt}><Icon name="agents" />Save &amp; reload</button></div>
            <div class="section-head"><h3>Revisions</h3><span>{versions.length}</span></div>
            <div class="revision-list">
              {versions.map((item) => (
                <button key={item.revision} class={`revision ${revision === item.revision ? "active" : ""}`} onClick={() => setRevision(item.revision)}>
                  <span><strong>Revision {item.revision}</strong><small>v{item.version} · {item.source} · {new Date(item.created_at).toLocaleString()}</small></span>
                  <code>{item.checksum.slice(0, 10)}</code>
                </button>
              ))}
            </div>
            {selectedVersion && (
              <div class="diff-panel">
                <div class="section-head"><h3>Revision {selectedVersion.revision} vs live</h3>
                  <button class="btn ghost" onClick={() => restore(selectedVersion.revision)}>Restore</button></div>
                <div class="diff">
                  {diffLines(livePrompt, savedPrompt).map((line, index) => (
                    <div key={index} class={`diff-line ${line.type}`}><span>{line.type === "add" ? "+" : line.type === "del" ? "−" : " "}</span><code>{line.text || " "}</code></div>
                  ))}
                </div>
              </div>
            )}
          </>
        ) : <p class="empty">Select an agent.</p>}
      </section>
    </div>
  );
}
