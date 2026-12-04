import { useEffect, useMemo, useState } from "preact/hooks";
import { api } from "../api";
import { Icon } from "../components/Icon";

export function AuditPage() {
  const [entries, setEntries] = useState<any[]>([]);
  const [query, setQuery] = useState("");
  const [eventType, setEventType] = useState("all");
  const [error, setError] = useState("");
  const [savedViews, setSavedViews] = useState<any[]>(() => {
    try { return JSON.parse(localStorage.getItem("vira-audit-views") || "[]"); }
    catch { return []; }
  });
  const [viewName, setViewName] = useState("");
  const [selectedView, setSelectedView] = useState("");

  async function load() {
    setError("");
    try {
      const data = await api<{ audit: any[] }>("/api/v1/admin/audit?limit=500");
      setEntries(data.audit || []);
    } catch (err) { setError(err instanceof Error ? err.message : "Audit load failed"); }
  }
  async function exportAudit(format: "json" | "csv") {
    const payload = visible;
    const blob = format === "json"
      ? new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" })
      : new Blob([
          ["created_at,event_type,user_id,detail", ...payload.map((entry) =>
            [entry.created_at, entry.event_type, entry.user_id ?? "", entry.detail ?? ""]
              .map((value) => `"${String(value).replaceAll('"', '""')}"`).join(","))].join("\n"),
        ], { type: "text/csv" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url; link.download = `vira-audit.${format}`; link.click();
    URL.revokeObjectURL(url);
  }
  function saveView() {
    if (!viewName.trim()) return;
    const views = [
      ...savedViews.filter((view) => view.name !== viewName.trim()),
      { name: viewName.trim(), eventType, query },
    ];
    setSavedViews(views); setViewName("");
    localStorage.setItem("vira-audit-views", JSON.stringify(views));
  }
  function loadView(name: string) {
    setSelectedView(name);
    const view = savedViews.find((item) => item.name === name);
    if (view) { setEventType(view.eventType); setQuery(view.query || ""); }
  }
  function deleteView(name: string) {
    const views = savedViews.filter((view) => view.name !== name);
    setSavedViews(views); setSelectedView("");
    localStorage.setItem("vira-audit-views", JSON.stringify(views));
  }
  useEffect(() => { load(); }, []);

  const types = useMemo(() => ["all", ...Array.from(new Set(entries.map((entry) => entry.event_type)))], [entries]);
  const visible = entries.filter((entry) =>
    (eventType === "all" || entry.event_type === eventType)
    && (!query || `${entry.event_type} ${entry.detail} ${entry.user_id}`.toLowerCase().includes(query.toLowerCase())));

  return (
    <div class="page audit-page">
      <div class="toolbar wrap">
        <button class="btn ghost" onClick={load} aria-label="Refresh"><Icon name="refresh" />Refresh</button>
        <button class="btn ghost" onClick={() => exportAudit("json")}><Icon name="send" />Export JSON</button>
        <button class="btn ghost" onClick={() => exportAudit("csv")}><Icon name="send" />Export CSV</button>
        <select value={eventType} onChange={(e) => setEventType((e.target as HTMLSelectElement).value)}>
          {types.map((type) => <option key={type} value={type}>{type}</option>)}
        </select>
        <input placeholder="Search events, users or details" value={query} onInput={(e) => setQuery((e.target as HTMLInputElement).value)} />
        <span class="count">{visible.length} events</span>
      </div>
      <div class="toolbar wrap">
        <input placeholder="Saved view name" value={viewName} onInput={(e) => setViewName((e.target as HTMLInputElement).value)} />
        <button class="btn ghost" onClick={saveView}>Save view</button>
        <select value={selectedView} onChange={(e) => loadView((e.target as HTMLSelectElement).value)}>
          <option value="">Saved views…</option>
          {savedViews.map((view) => <option key={view.name} value={view.name}>{view.name}</option>)}
        </select>
        {selectedView && <button class="btn ghost danger" onClick={() => deleteView(selectedView)}>Delete view</button>}
      </div>
      {error && <p class="error-text">{error}</p>}
      <section class="panel">
        <header class="panel-head"><div><span class="eyebrow">Security</span><h2>Audit log</h2></div></header>
        <div class="table-wrap"><table>
          <thead><tr><th>Time</th><th>Event</th><th>User</th><th>Detail</th></tr></thead>
          <tbody>{visible.map((entry, index) => (
            <tr key={entry.audit_id || index}>
              <td>{entry.created_at ? new Date(entry.created_at).toLocaleString() : "—"}</td>
              <td><code>{entry.event_type}</code></td>
              <td>{entry.user_id ?? "system"}</td>
              <td>{entry.detail || "—"}</td>
            </tr>
          ))}</tbody>
        </table>{!visible.length && <p class="empty">No matching audit events.</p>}</div>
      </section>
    </div>
  );
}
