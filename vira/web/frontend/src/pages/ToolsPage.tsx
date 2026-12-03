import { useEffect, useMemo, useState } from "preact/hooks";
import { api } from "../api";
import { Icon } from "../components/Icon";

interface ToolMeta { qualified_name?: string; name: string; title?: string; description?: string; category?: string; side_effects?: string; permissions?: string[]; provider?: string; }

export function ToolsPage() {
  const [tools, setTools] = useState<ToolMeta[]>([]);
  const [calls, setCalls] = useState<any[]>([]);
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("all");
  const [error, setError] = useState("");

  useEffect(() => {
    api<any>("/api/v1/system/orchestration")
      .then((data) => setTools(data.tools?.metadata || (data.tools?.names || []).map((name: string) => ({ name }))))
      .catch(() => setError("Could not load the tool catalog."));
    api<any>("/api/v1/tools/calls")
      .then((data) => setCalls(data.tool_calls || []))
      .catch(() => undefined);
  }, []);

  const categories = useMemo(() => ["all", ...Array.from(new Set(tools.map((tool) => tool.category || tool.provider || "local")))], [tools]);
  const filtered = tools.filter((tool) => {
    const text = `${tool.name} ${tool.title || ""} ${tool.description || ""} ${tool.category || ""}`.toLowerCase();
    return (category === "all" || (tool.category || tool.provider || "local") === category) && text.includes(query.toLowerCase());
  });

  return (
    <div class="page">
      <div class="toolbar">
        <label class="search"><Icon name="search" /><input placeholder="Search tools…" value={query} onInput={(e) => setQuery((e.target as HTMLInputElement).value)} /></label>
        <select value={category} onChange={(e) => setCategory((e.target as HTMLSelectElement).value)}>
          {categories.map((item) => <option key={item} value={item}>{item === "all" ? "All categories" : item}</option>)}
        </select>
        <span class="count">{filtered.length} tools</span>
      </div>
      {error && <p class="error-text">{error}</p>}
      <div class="card-grid">
        {filtered.map((tool) => (
          <article class="tool-card" key={tool.qualified_name || tool.name}>
            <div class="tool-head"><h3>{tool.title || tool.name}</h3><span class="badge">{tool.side_effects || "read"}</span></div>
            <code class="qualified">{tool.qualified_name || tool.name}</code>
            <p>{tool.description || "No description provided."}</p>
            <div class="chips">{(tool.permissions || []).map((item) => <span class="chip" key={item}>{item}</span>)}</div>
          </article>
        ))}
        {!filtered.length && <p class="empty">No tools match this filter.</p>}
      </div>
      <section class="panel">
        <header class="panel-head"><div><span class="eyebrow">Audit</span><h2>Recent tool calls</h2></div><span class="count">{calls.length}</span></header>
        <div class="table-wrap"><table>
          <thead><tr><th>Tool</th><th>Status</th><th>Agent</th><th>Duration</th><th>When</th></tr></thead>
          <tbody>
            {calls.slice(0, 50).map((call) => (
              <tr key={call.id}><td><code>{call.tool_name}</code></td><td><span class={`badge ${call.status === "succeeded" ? "ok" : "bad"}`}>{call.status}</span></td>
                <td>{call.agent_id || "—"}</td><td>{Number(call.duration_seconds || 0).toFixed(2)}s</td><td>{new Date(call.created_at).toLocaleString()}</td></tr>
            ))}
          </tbody>
        </table>{!calls.length && <p class="empty">No tool calls recorded yet.</p>}</div>
      </section>
    </div>
  );
}
