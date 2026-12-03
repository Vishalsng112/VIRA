import { useEffect, useState } from "preact/hooks";
import { api } from "../api";
import { Icon } from "../components/Icon";
import type { Principal } from "../types";

export function OperationsPage({ user }: { user: Principal }) {
  const [health, setHealth] = useState<any>(null);
  const [components, setComponents] = useState<any[]>([]);
  const [conformance, setConformance] = useState<any>(null);
  const [alerts, setAlerts] = useState<any[]>([]);
  const [error, setError] = useState("");
  const admin = user.roles.includes("admin");

  async function load() {
    setError("");
    try {
      const [h, c, f, a] = await Promise.all([
        api<any>("/api/v1/system/health"),
        api<any>("/api/v1/kernel/components"),
        api<any>("/api/v1/kernel/conformance"),
        api<any>("/api/v1/ops/alerts").catch(() => ({ alerts: [] })),
      ]);
      setHealth(h); setComponents(c.components || []); setConformance(f); setAlerts(a.alerts || []);
    } catch (err) { setError(err instanceof Error ? err.message : "Load failed"); }
  }
  useEffect(() => { if (admin) load(); }, [admin]);

  if (!admin) return <div class="page-empty"><Icon name="operations" size={28} /><h2>Operations</h2><p>Administrator access is required.</p></div>;

  return (
    <div class="page operations-page">
      <div class="toolbar"><button class="btn ghost" onClick={load}><Icon name="refresh" />Refresh</button>
        <span class="count">{health?.kernel_state || "unknown"}</span></div>
      {error && <p class="error-text">{error}</p>}
      <div class="kpis">
        <div class="kpi"><span class="kpi-label">Kernel</span><strong class="kpi-value">{health?.kernel_state || "—"}</strong><span class="kpi-sub">schema v{health?.schema_version ?? "—"}</span></div>
        <div class="kpi"><span class="kpi-label">Components</span><strong class="kpi-value">{components.length}</strong><span class="kpi-sub">{components.filter((c) => c.state === "running").length} running</span></div>
        <div class="kpi"><span class="kpi-label">Conformance</span><strong class="kpi-value">{conformance?.ok ? "OK" : "Check"}</strong><span class="kpi-sub">{conformance?.findings?.length || 0} findings</span></div>
        <div class="kpi"><span class="kpi-label">Alerts</span><strong class="kpi-value">{alerts.length}</strong><span class="kpi-sub">{alerts.filter((a) => a.severity === "critical").length} critical</span></div>
      </div>

      {alerts.length > 0 && (
        <section class="panel"><header class="panel-head"><div><span class="eyebrow">Attention</span><h2>Alerts</h2></div></header>
          <div class="stack">{alerts.map((alert, index) => (
            <article class={`alert ${alert.severity || "warning"}`} key={index}><strong>{alert.title || alert.name || "Alert"}</strong><p>{alert.detail || alert.message || ""}</p></article>
          ))}</div>
        </section>
      )}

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
