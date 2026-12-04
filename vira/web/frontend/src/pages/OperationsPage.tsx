import { useEffect, useState } from "preact/hooks";
import { api } from "../api";
import { Icon } from "../components/Icon";
import type { Principal } from "../types";

export function OperationsPage({ user }: { user: Principal }) {
  const [health, setHealth] = useState<any>(null);
  const [components, setComponents] = useState<any[]>([]);
  const [conformance, setConformance] = useState<any>(null);
  const [alerts, setAlerts] = useState<any[]>([]);
  const [backups, setBackups] = useState<any[]>([]);
  const [worker, setWorker] = useState<any>(null);
  const [broker, setBroker] = useState<any>(null);
  const [outbox, setOutbox] = useState<any[]>([]);
  const [metrics, setMetrics] = useState<any>(null);
  const [logs, setLogs] = useState<any[]>([]);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const admin = user.roles.includes("admin");

  async function load() {
    setError("");
    try {
      const [h, c, f, a, b, w, br, o, m, l] = await Promise.all([
        api<any>("/api/v1/system/health"),
        api<any>("/api/v1/kernel/components"),
        api<any>("/api/v1/kernel/conformance"),
        api<any>("/api/v1/ops/alerts").catch(() => ({ alerts: [] })),
        api<any>("/api/v1/operations/backups").catch(() => []),
        api<any>("/api/v1/operations/worker/health").catch(() => null),
        api<any>("/api/v1/operations/broker").catch(() => null),
        api<any>("/api/v1/operations/outbox").catch(() => []),
        api<any>("/api/v1/system/metrics").catch(() => null),
        api<any[]>("/api/v1/system/logs?limit=100").catch(() => []),
      ]);
      setHealth(h); setComponents(c.components || []); setConformance(f); setAlerts(a.alerts || []);
      setBackups(b || []); setWorker(w); setBroker(br); setOutbox(o || []);
      setMetrics(m); setLogs(l || []);
    } catch (err) { setError(err instanceof Error ? err.message : "Load failed"); }
  }
  useEffect(() => { if (admin) load(); }, [admin]);

  async function maintenance(name: string) {
    setMessage("");
    try {
      const result = await api<any>(`/api/v1/operations/maintenance/${name}`, { method: "POST" });
      setMessage(`${result.job}: ${result.detail || result.affected}`);
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "Maintenance failed"); }
  }
  async function createBackup() {
    try { await api("/api/v1/operations/backups", { method: "POST" }); setMessage("Backup created."); await load(); }
    catch (err) { setError(err instanceof Error ? err.message : "Backup failed"); }
  }
  async function restoreBackup(id: string) {
    if (!confirm("Restore this backup while the server is running?")) return;
    try { await api(`/api/v1/operations/backups/${id}/restore-live`, { method: "POST" }); setMessage("Backup restored."); await load(); }
    catch (err) { setError(err instanceof Error ? err.message : "Restore failed"); }
  }
  async function pruneBackups() {
    try { const result = await api<any>("/api/v1/operations/backups/prune?keep=7", { method: "POST" }); setMessage(`Removed ${result.removed} backups.`); await load(); }
    catch (err) { setError(err instanceof Error ? err.message : "Prune failed"); }
  }
  async function ackAlert(id: string) {
    await api(`/api/v1/operations/alerts/${id}/ack`, { method: "POST" }).catch((err) => setError(err.message));
    await load();
  }

  if (!admin) return <div class="page-empty"><Icon name="operations" size={28} /><h2>Operations</h2><p>Administrator access is required.</p></div>;

  return (
    <div class="page operations-page">
      <div class="toolbar"><button class="btn ghost" onClick={load} aria-label="Refresh"><Icon name="refresh" />Refresh</button>
        <span class="count">{health?.kernel_state || "unknown"}</span></div>
      {error && <p class="error-text">{error}</p>}
      {message && <p class="notice success">{message}</p>}
      <div class="toolbar wrap">
        <button class="btn ghost" onClick={() => maintenance("retention")}>Run retention</button>
        <button class="btn ghost" onClick={() => maintenance("rollup")}>Roll up devices</button>
        <button class="btn ghost" onClick={() => maintenance("reindex")}>Reindex knowledge</button>
        <button class="btn ghost" onClick={() => maintenance("backup")}>Create backup</button>
        <button class="btn ghost" onClick={createBackup}>Backup API</button>
        <button class="btn ghost" onClick={pruneBackups}>Prune backups</button>
      </div>
      <div class="kpis">
        <div class="kpi"><span class="kpi-label">Kernel</span><strong class="kpi-value">{health?.kernel_state || "—"}</strong><span class="kpi-sub">schema v{health?.schema_version ?? "—"}</span></div>
        <div class="kpi"><span class="kpi-label">Components</span><strong class="kpi-value">{components.length}</strong><span class="kpi-sub">{components.filter((c) => c.state === "running").length} running</span></div>
        <div class="kpi"><span class="kpi-label">Conformance</span><strong class="kpi-value">{conformance?.ok ? "OK" : "Check"}</strong><span class="kpi-sub">{conformance?.findings?.length || 0} findings</span></div>
        <div class="kpi"><span class="kpi-label">Alerts</span><strong class="kpi-value">{alerts.length}</strong><span class="kpi-sub">{alerts.filter((a) => a.severity === "critical").length} critical</span></div>
      </div>

      {alerts.length > 0 && (
        <section class="panel"><header class="panel-head"><div><span class="eyebrow">Attention</span><h2>Alerts</h2></div></header>
          <div class="stack">{alerts.map((alert, index) => (
            <article class={`alert ${alert.severity || "warning"}`} key={alert.alert_id || index}>
              <strong>{alert.component || alert.title || alert.name || "Alert"}</strong><p>{alert.message || alert.detail || ""}</p>
              {alert.alert_id && !alert.acknowledged && <button class="btn ghost" onClick={() => ackAlert(alert.alert_id)}>Acknowledge</button>}
            </article>
          ))}</div>
        </section>
      )}

      <div class="grid two">
        <section class="panel">
          <header class="panel-head"><div><span class="eyebrow">Recovery</span><h2>Backups</h2></div><span class="count">{backups.length}</span></header>
          <div class="stack">{backups.map((backup) => (
            <article class="item-card" key={backup.backup_id}>
              <div class="item-head"><strong>{backup.path.split("/").pop()}</strong><span class="badge">{backup.encrypted ? "encrypted" : "plain"}</span></div>
              <small>{new Date(backup.created_at).toLocaleString()} · {Math.round(backup.size_bytes / 1024)} KB</small>
              <div class="row-actions"><button class="btn ghost" onClick={() => restoreBackup(backup.backup_id)}>Restore live</button></div>
            </article>
          ))}{!backups.length && <p class="empty">No backups yet.</p>}</div>
        </section>

        <section class="panel">
          <header class="panel-head"><div><span class="eyebrow">Scale-out</span><h2>Worker and broker</h2></div></header>
          <div class="kv-grid">
            <div><span>Broker</span><strong>{broker?.backend || "—"}</strong></div>
            <div><span>Queued</span><strong>{broker?.queued ?? 0}</strong></div>
            <div><span>Running</span><strong>{broker?.running ?? 0}</strong></div>
            <div><span>Dead letter</span><strong>{broker?.dead_letter ?? 0}</strong></div>
            <div><span>Worker leases</span><strong>{worker?.leases ?? 0}</strong></div>
            <div><span>Worker running</span><strong>{worker?.running ?? 0}</strong></div>
          </div>
        </section>
      </div>

      <div class="grid two">
        <section class="panel">
          <header class="panel-head"><div><span class="eyebrow">Telemetry</span><h2>Runtime metrics</h2></div></header>
          <div class="stack">
            {Object.entries(metrics?.counters || {}).slice(0, 12).map(([name, value]: any) => {
              const max = Math.max(...Object.values(metrics?.counters || {}).map((item: any) => Number(item) || 0), 1);
              return <div class="metric-row" key={name}><span><code>{name}</code><strong>{value}</strong></span>
                <div class="metric-bar"><i style={{ width: `${Math.min(100, (Number(value) / max) * 100)}%` }} /></div></div>;
            })}
            {!Object.keys(metrics?.counters || {}).length && <p class="empty">No counters yet.</p>}
          </div>
        </section>
        <section class="panel">
          <header class="panel-head"><div><span class="eyebrow">Diagnostics</span><h2>Recent logs</h2></div>
            <button class="icon-btn" onClick={load} aria-label="Refresh"><Icon name="refresh" /></button></header>
          <div class="log-view">{logs.map((entry, index) => (
            <div class={`log-line ${String(entry.level || "").toLowerCase()}`} key={index}>
              <span>{entry.timestamp ? new Date(entry.timestamp).toLocaleTimeString() : ""}</span>
              <strong>{entry.level}</strong><code>{entry.logger}</code><p>{entry.message}</p>
            </div>
          ))}{!logs.length && <p class="empty">No logs captured.</p>}</div>
        </section>
      </div>

      <section class="panel">
        <header class="panel-head"><div><span class="eyebrow">Events</span><h2>Outbox</h2></div><span class="count">{outbox.length}</span></header>
        <div class="table-wrap"><table>
          <thead><tr><th>Type</th><th>Status</th><th>Attempts</th><th>Created</th></tr></thead>
          <tbody>{outbox.slice(0, 30).map((event) => (
            <tr key={event.event_id}><td><code>{event.event_type}</code></td><td><span class={`badge ${event.status === "published" ? "ok" : event.status === "failed" ? "bad" : ""}`}>{event.status}</span></td>
              <td>{event.attempts}</td><td>{new Date(event.created_at).toLocaleString()}</td></tr>
          ))}</tbody>
        </table>{!outbox.length && <p class="empty">No outbox events.</p>}</div>
      </section>

      <section class="panel bento-8">
        <header class="panel-head"><div><span class="eyebrow">Kernel</span><h2>Components</h2></div><span class="count">{components.length}</span></header>
        <div class="table-wrap"><table>
          <thead><tr><th>Component</th><th>Kind</th><th>Version</th><th>State</th><th>Epoch</th><th>Health</th></tr></thead>
          <tbody>{components.map((component) => (
            <tr key={component.id}><td><code>{component.id}</code></td><td>{component.kind}</td><td>{component.version}</td>
              <td><span class={`badge ${component.state === "running" ? "ok" : ""}`}>{component.state}</span></td>
              <td>{component.health?.epoch ?? component.epoch ?? "—"}</td>
              <td><span class={`badge ${component.health?.health === "healthy" ? "ok" : component.health?.health === "failed" ? "bad" : ""}`}>{component.health?.health || "unknown"}</span></td></tr>
          ))}</tbody>
        </table></div>
      </section>

      {conformance && (
        <section class="panel bento-4"><header class="panel-head"><div><span class="eyebrow">Contracts</span><h2>Graph conformance</h2></div>
          <span class={`badge ${conformance.ok ? "ok" : "bad"}`}>{conformance.ok ? "Passing" : "Findings"}</span></header>
          {conformance.findings?.length ? <div class="stack">{conformance.findings.map((finding: any, index: number) => (
            <article class="item-card" key={index}><div class="item-head"><strong>{finding.code}</strong><code>{finding.component_id}</code></div><p>{finding.message}</p></article>
          ))}</div> : <p class="empty">No graph violations.</p>}
        </section>
      )}
    </div>
  );
}
