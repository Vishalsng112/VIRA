import { useEffect, useState } from "preact/hooks";
import { api, ApiError } from "../api";
import { Icon } from "../components/Icon";
import type { Principal } from "../types";

interface AgentRow {
  agent_id: string; name: string; version: string; description: string;
  module: string; class_name: string; enabled: boolean; strategy?: string;
  config: Record<string, any>; capabilities?: any[]; subscribed_events?: string[];
}
interface CatalogItem {
  name: string; description: string; prompt: string; mode: string; policy: string;
  strategy: string;
  max_steps: number; expose: string[] | null; model?: string | null;
  temperature?: number | null; color?: string | null; hidden: boolean;
  source: string; editable: boolean; kind: string;
}
interface ProfileForm {
  name: string; description: string; mode: string; policy: string; strategy: string;
  max_steps: number; expose: string; prompt: string; model: string;
  temperature: string; color: string; hidden: boolean;
}
const strategies = [
  ["auto", "Auto — evaluate the request and choose"],
  ["direct", "Direct — one model call, no tools"],
  ["react", "ReAct — tool loop"],
  ["plan_execute", "Plan + execute — structured plan"],
  ["review", "Review — answer, review and repair"],
  ["reflexion", "Reflexion — reflect and retry"],
  ["supervisor", "Supervisor — route to specialists"],
];
const emptyProfile: ProfileForm = {
  name: "", description: "", mode: "primary", policy: "chat", strategy: "auto",
  max_steps: 5, expose: "", prompt: "", model: "", temperature: "",
  color: "", hidden: false,
};
function profilePath(name: string) {
  return name.split("/").map(encodeURIComponent).join("/");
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
  const [view, setView] = useState<"registry" | "catalog">("registry");
  const [catalog, setCatalog] = useState<{ profiles_dir: string; items: CatalogItem[] }>({ profiles_dir: "", items: [] });
  const [profile, setProfile] = useState<ProfileForm>(emptyProfile);
  const [editing, setEditing] = useState(false);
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

  useEffect(() => { if (admin) { loadAgents(); loadCatalog(); } }, [admin]);

  async function loadCatalog() {
    try {
      setCatalog(await api<{ profiles_dir: string; items: CatalogItem[] }>("/api/v1/agents/catalog"));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load profile catalog");
    }
  }

  function editProfile(item?: CatalogItem, asTemplate = false) {
    setEditing(Boolean(item && item.editable && !asTemplate));
    setProfile(item ? {
      name: asTemplate ? `custom/${item.name.replaceAll("/", "-")}` : item.name,
      description: item.description,
      mode: item.mode,
      policy: item.policy,
      strategy: item.strategy || "react",
      max_steps: item.max_steps,
      expose: (item.expose || []).join(", "),
      prompt: item.prompt,
      model: item.model || "",
      temperature: item.temperature != null ? String(item.temperature) : "",
      color: item.color || "",
      hidden: item.hidden,
    } : { ...emptyProfile });
    setNotice(item && !asTemplate ? "Editing custom profile." : "Creating a profile.");
  }

  function loadProfilePrompt(item: CatalogItem) {
    editProfile(item, !item.editable);
  }

  async function saveProfile(event: Event) {
    event.preventDefault();
    setError(""); setNotice("");
    try {
      const payload = {
        ...profile,
        max_steps: Number(profile.max_steps) || 5,
        expose: profile.expose.trim()
          ? profile.expose.split(",").map((item) => item.trim()).filter(Boolean)
          : null,
        temperature: profile.temperature.trim() ? Number(profile.temperature) : null,
        model: profile.model.trim() || null,
        color: profile.color.trim() || null,
      };
      const result = await api<{ applied: boolean }>("/api/v1/agents/profiles", {
        method: "POST", body: JSON.stringify(payload),
      });
      setNotice(result.applied ? "Profile saved and live." : "Profile saved. Restart or reload to apply.");
      setEditing(true);
      await Promise.all([loadCatalog(), loadAgents()]);
    } catch (err) { setError(err instanceof ApiError ? err.message : "Profile save failed"); }
  }

  async function removeProfile(name: string) {
    if (!confirm(`Delete custom profile ${name}?`)) return;
    try {
      await api(`/api/v1/agents/profiles/${profilePath(name)}`, { method: "DELETE" });
      setNotice(`Deleted ${name}.`);
      if (profile.name === name) { setProfile({ ...emptyProfile }); setEditing(false); }
      await loadCatalog();
    } catch (err) { setError(err instanceof ApiError ? err.message : "Delete failed"); }
  }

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

  const catalogView = (
    <div class="two-col">
      <section class="panel">
        <header class="panel-head"><div><span class="eyebrow">Catalog</span><h2>Profiles &amp; subagents</h2></div>
          <button class="btn primary" onClick={() => editProfile()}><Icon name="plus" />New profile</button></header>
        <div class="stack">
          {catalog.items.map((item) => (
            <article key={item.name} class={`list-card ${profile.name === item.name ? "active" : ""}`}>
              <span class="avatar">{item.name.charAt(0).toUpperCase()}</span>
              <div class="grow">
                <strong>{item.name}</strong>
                <small>{item.kind} · {item.mode} · {item.policy} · {item.strategy} · {item.max_steps} steps</small>
                <small>{item.description}</small>
              </div>
              <div class="row-actions">
                <span class={`badge ${item.editable ? "ok" : ""}`}>{item.editable ? "custom" : "built-in"}</span>
                <button class="icon-btn tiny" title={item.editable ? "Edit" : "Use as template"} onClick={() => loadProfilePrompt(item)}><Icon name={item.editable ? "edit" : "plus"} size={14} /></button>
                {item.editable && <button class="icon-btn tiny" title="Delete" onClick={() => removeProfile(item.name)}><Icon name="trash" size={14} /></button>}
              </div>
            </article>
          ))}
          {!catalog.items.length && <p class="empty">No profiles discovered.</p>}
        </div>
      </section>
      <section class="panel">
        <header class="panel-head"><div><span class="eyebrow">{editing ? "Custom profile" : "New profile"}</span><h2>{profile.name || "Profile editor"}</h2></div>
          <span class="badge">{profile.mode}</span></header>
        {error && <p class="error-text">{error}</p>}
        {notice && <p class="notice success">{notice}</p>}
        <form class="form" onSubmit={saveProfile}>
          <div class="form-row">
            <label class="field grow"><span>Name</span><input value={profile.name} disabled={editing} onInput={(e) => setProfile({ ...profile, name: (e.target as HTMLInputElement).value })} placeholder="custom/reviewer" required /></label>
            <label class="field grow"><span>Mode</span><select value={profile.mode} onInput={(e) => setProfile({ ...profile, mode: (e.target as HTMLSelectElement).value })}><option value="primary">primary</option><option value="subagent">subagent</option><option value="all">all</option></select></label>
          </div>
          <label class="field"><span>Description</span><input value={profile.description} onInput={(e) => setProfile({ ...profile, description: (e.target as HTMLInputElement).value })} placeholder="When should this agent be selected or delegated to?" /></label>
          <div class="form-row">
            <label class="field grow"><span>Policy</span><select value={profile.policy} onInput={(e) => setProfile({ ...profile, policy: (e.target as HTMLSelectElement).value })}><option value="chat">chat</option><option value="coder">coder</option></select></label>
            <label class="field grow"><span>Strategy</span><select value={profile.strategy} onInput={(e) => setProfile({ ...profile, strategy: (e.target as HTMLSelectElement).value })}>{strategies.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
            <label class="field"><span>Max steps</span><input type="number" min={1} max={50} value={profile.max_steps} onInput={(e) => setProfile({ ...profile, max_steps: Number((e.target as HTMLInputElement).value) })} /></label>
          </div>
          <p class="field-help">Auto uses tool need, complexity, risk, domains, attachments, previous failures and remaining budget. Explicit strategies always win.</p>
          <label class="field"><span>Expose tools</span><input value={profile.expose} onInput={(e) => setProfile({ ...profile, expose: (e.target as HTMLInputElement).value })} placeholder="workspace.read_file, vira.knowledge_search (blank = all visible)" /></label>
          <label class="field"><span>System prompt</span><textarea class="prompt-editor" rows={9} value={profile.prompt} onInput={(e) => setProfile({ ...profile, prompt: (e.target as HTMLTextAreaElement).value })} required /></label>
          <div class="row-actions"><button class="btn primary" type="submit"><Icon name="agents" />Save profile</button>
            {editing && <button class="btn ghost" type="button" onClick={() => removeProfile(profile.name)}><Icon name="trash" />Delete</button>}</div>
        </form>
      </section>
    </div>
  );

  return (
    <div>
      <div class="tabs">
        <button class={view === "registry" ? "active" : ""} onClick={() => setView("registry")}>Registry</button>
        <button class={view === "catalog" ? "active" : ""} onClick={() => { setView("catalog"); loadCatalog(); }}>Catalog</button>
      </div>
      {view === "catalog" ? catalogView : (
    <div class="two-col">
      <section class="panel">
        <header class="panel-head"><div><span class="eyebrow">Registry</span><h2>Agents</h2></div><span class="count">{agents.length}</span></header>
        <div class="stack">
          {agents.map((item) => (
            <button key={item.agent_id} class={`list-card ${selected === item.agent_id ? "active" : ""}`} onClick={() => selectAgent(item.agent_id)}>
              <span class="avatar">{item.name.charAt(0)}</span>
              <span class="grow"><strong>{item.name}</strong><small>{item.agent_id} · v{item.version}{item.strategy ? ` · ${item.strategy}` : ""}</small></span>
              <span class={`badge ${item.enabled ? "ok" : ""}`}>{item.enabled ? "Enabled" : "Disabled"}</span>
            </button>
          ))}
          {!agents.length && <p class="empty">No persisted agents.</p>}
        </div>
      </section>
      <section class="panel">
        {agent ? (
          <>
            <header class="panel-head"><div><span class="eyebrow">Definition</span><h2>{agent.name}</h2></div><div class="row-actions">{agent.strategy && <span class="badge ok">{agent.strategy}</span>}<span class="badge">{agent.class_name}</span></div></header>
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
      )}
    </div>
  );
}
