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
  const [selected, setSelected] = useState<ToolMeta | null>(null);
  const [schema, setSchema] = useState<any>(null);
  const [args, setArgs] = useState("{}");
  const [result, setResult] = useState<any>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<any>("/api/v1/system/orchestration")
      .then((data) => setTools(data.tools?.metadata || (data.tools?.names || []).map((name: string) => ({ name }))))
      .catch(() => setError("Could not load the tool catalog."));
    api<any>("/api/v1/tools/calls")
      .then((data) => setCalls(data.tool_calls || []))
      .catch(() => undefined);
  }, []);

  async function chooseTool(tool: ToolMeta) {
    setSelected(tool); setSchema(null); setResult(null);
    try {
      const descriptor = await api<any>(`/api/v1/tools/${encodeURIComponent(tool.qualified_name || tool.name)}`);
      setSchema(descriptor);
      const properties = descriptor.input_schema?.properties || {};
      const example: Record<string, any> = {};
      Object.entries(properties).forEach(([name, value]: any) => {
        example[name] = value.type === "number" || value.type === "integer" ? 0
          : value.type === "boolean" ? false : value.type === "array" ? [] : "";
      });
      setArgs(JSON.stringify(example, null, 2));
    } catch (err) { setError(err instanceof Error ? err.message : "Schema load failed"); }
  }
  async function invokeTool() {
    if (!selected) return;
    setBusy(true); setResult(null); setError("");
    try {
      const data = await api<any>(`/api/v1/tools/${encodeURIComponent(selected.qualified_name || selected.name)}/invoke`, {
        method: "POST", body: JSON.stringify({ arguments: JSON.parse(args || "{}") }),
      });
      setResult(data);
    } catch (err) { setError(err instanceof Error ? err.message : "Invocation failed"); }
    finally { setBusy(false); }
  }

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
          <button class={`tool-card ${selected?.name === tool.name ? "active" : ""}`} key={tool.qualified_name || tool.name} onClick={() => chooseTool(tool)}>
            <div class="tool-head"><h3>{tool.title || tool.name}</h3><span class="badge">{tool.side_effects || "read"}</span></div>
            <code class="qualified">{tool.qualified_name || tool.name}</code>
            <p>{tool.description || "No description provided."}</p>
            <div class="chips">{(tool.permissions || []).map((item) => <span class="chip" key={item}>{item}</span>)}</div>
          </button>
        ))}
        {!filtered.length && <p class="empty">No tools match this filter.</p>}
      </div>
      <section class="panel">
        <header class="panel-head"><div><span class="eyebrow">Audit</span><h2>Recent tool calls</h2></div><span class="count">{calls.length}</span></header>
        <div class="table-wrap"><table>
          <thead><tr><th>Tool</th><th>Status</th><th>Agent</th><th>Duration</th><th>When</th></tr></thead>
          <tbody>
            {calls.slice(0, 50).map((call) => (
              <tr key={call.call_id}><td><code>{call.tool_name}</code></td><td><span class={`badge ${call.status === "ok" ? "ok" : "bad"}`}>{call.status}</span></td>
                <td>{call.user_id ?? "—"}</td><td>{Number(call.duration_ms || 0).toFixed(0)}ms</td><td>{call.created_at ? new Date(call.created_at).toLocaleString() : "—"}</td></tr>
            ))}
          </tbody>
        </table>{!calls.length && <p class="empty">No tool calls recorded yet.</p>}</div>
      </section>
      {selected && (
        <section class="panel">
          <header class="panel-head"><div><span class="eyebrow">Invoke</span><h2>{selected.name}</h2></div>
            <span class="badge">{schema?.metadata?.capabilities?.join(", ") || "tool"}</span></header>
          <p>{schema?.metadata?.description || selected.description}</p>
          <div class="form-row">
            <label class="field grow"><span>Arguments</span><textarea class="editor compact" value={args} onInput={(e) => setArgs((e.target as HTMLTextAreaElement).value)} /></label>
            <label class="field grow"><span>Input schema</span><pre class="config-view compact">{JSON.stringify(schema?.input_schema || {}, null, 2)}</pre></label>
          </div>
          {error && <p class="error-text">{error}</p>}
          <div class="toolbar"><button class="btn primary" onClick={invokeTool} disabled={busy}>{busy ? "Invoking…" : "Invoke tool"}</button></div>
          {result && <pre class="config-view compact response-view">{JSON.stringify(result, null, 2)}</pre>}
        </section>
      )}
    </div>
  );
}
