import { useEffect, useState } from "preact/hooks";
import { api } from "../api";
import { Icon } from "../components/Icon";
import { navigate } from "../router";

function number(value: any): string {
  const parsed = Number(value || 0);
  return Number.isFinite(parsed) ? parsed.toLocaleString() : "0";
}

export function OverviewPage() {
  const [health, setHealth] = useState<any>(null);
  const [fleet, setFleet] = useState<any>(null);
  const [knowledge, setKnowledge] = useState<any>(null);
  const [runs, setRuns] = useState<any>(null);
  const [usage, setUsage] = useState<any[]>([]);
  const [alerts, setAlerts] = useState<any[]>([]);
  const [broker, setBroker] = useState<any>(null);
  const [conversations, setConversations] = useState<any[]>([]);
  const [recentRuns, setRecentRuns] = useState<any[]>([]);
  const [error, setError] = useState("");

  async function load() {
    setError("");
    try {
      const results = await Promise.allSettled([
        api<any>("/api/v1/system/health"),
        api<any>("/api/v1/devices/fleet"),
        api<any>("/api/v1/knowledge/health"),
        api<any>("/api/v1/runs/metrics"),
        api<any>("/api/v1/tools/usage"),
        api<any>("/api/v1/operations/alerts"),
        api<any>("/api/v1/operations/broker"),
        api<any>("/api/v1/conversations?limit=6"),
        api<any>("/api/v1/runs?limit=6"),
      ]);
      const value = (index: number, fallback: any) =>
        results[index].status === "fulfilled" ? (results[index] as any).value : fallback;
      setHealth(value(0, null));
      setFleet(value(1, null));
      setKnowledge(value(2, null));
      setRuns(value(3, null));
      setUsage(value(4, []));
      setAlerts(value(5, []));
      setBroker(value(6, null));
      setConversations(value(7, { conversations: [] }).conversations || []);
      setRecentRuns(value(8, { runs: [] }).runs || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Overview failed to load");
    }
  }
  useEffect(() => { load(); }, []);

  const healthy = health?.state === "healthy";
  const knowledgeStats = knowledge?.knowledge || {};
  const platforms = Object.entries(fleet?.platforms || {});

  return (
    <div class="page overview-page">
      <div class="toolbar">
        <button class="btn ghost" onClick={load} aria-label="Refresh"><Icon name="refresh" />Refresh</button>
        <span class={`badge ${healthy ? "ok" : "bad"}`}>{health?.state || "unknown"}</span>
        <span class="count">database {health?.database ? "online" : "offline"}</span>
      </div>
      {error && <p class="error-text">{error}</p>}

      <div class="kpis">
        <button class="kpi" onClick={() => navigate("/app/devices")}>
          <span class="kpi-label">Devices</span><strong class="kpi-value">{number(fleet?.devices)}</strong>
          <span class="kpi-sub">{number(fleet?.active)} active · {number(fleet?.events_today)} events today</span>
        </button>
        <button class="kpi" onClick={() => navigate("/app/knowledge")}>
          <span class="kpi-label">Knowledge</span><strong class="kpi-value">{number(knowledgeStats.total)}</strong>
          <span class="kpi-sub">{number(knowledgeStats.verified)} verified · {number(knowledge?.embeddings)} embeddings</span>
        </button>
        <button class="kpi" onClick={() => navigate("/app/agents")}>
          <span class="kpi-label">Agent runs</span><strong class="kpi-value">{number(runs?.runs)}</strong>
          <span class="kpi-sub">{number(runs?.succeeded)} succeeded · {number(runs?.failed)} failed</span>
        </button>
        <button class="kpi" onClick={() => navigate("/app/tools")}>
          <span class="kpi-label">Tool calls</span><strong class="kpi-value">{number(runs?.tool_calls)}</strong>
          <span class="kpi-sub">{number(usage.length)} tools used</span>
        </button>
        <button class="kpi" onClick={() => navigate("/app/operations")}>
          <span class="kpi-label">Alerts</span><strong class="kpi-value">{number(alerts.length)}</strong>
          <span class="kpi-sub">{number(broker?.queued)} queued jobs</span>
        </button>
      </div>

      <div class="grid two">
        <section class="panel">
          <header class="panel-head"><div><span class="eyebrow">Activity</span><h2>Recent conversations</h2></div>
            <button class="btn ghost" onClick={() => navigate("/app/chat")}>Open chat</button></header>
          <div class="stack">
            {conversations.map((conversation: any) => (
              <button class="list-card" key={conversation.id || conversation.conversation_id}
                onClick={() => navigate(`/app/chat/${conversation.id || conversation.conversation_id}`)}>
                <Icon name="chat" /><span class="grow"><strong>{conversation.title || "Untitled"}</strong>
                  <small>{conversation.updated_at ? new Date(conversation.updated_at).toLocaleString() : ""}</small></span>
              </button>
            ))}
            {!conversations.length && <p class="empty">No conversations yet.</p>}
          </div>
        </section>

        <section class="panel">
          <header class="panel-head"><div><span class="eyebrow">Runtime</span><h2>Recent runs</h2></div>
            <button class="btn ghost" onClick={() => navigate("/app/automations")}>Automations</button></header>
          <div class="stack">
            {recentRuns.map((run: any) => (
              <article class="list-card" key={run.run_id}>
                <span class={`dot ${run.status === "succeeded" ? "active" : run.status === "failed" ? "revoked" : ""}`} />
                <span class="grow"><strong>{run.agent_id || "agent"}</strong><small>{run.result || run.error || run.status}</small></span>
                <span class="badge">{run.status}</span>
              </article>
            ))}
            {!recentRuns.length && <p class="empty">No agent runs yet.</p>}
          </div>
        </section>
      </div>

      <div class="grid two">
        <section class="panel">
          <header class="panel-head"><div><span class="eyebrow">Fleet</span><h2>Platforms</h2></div>
            <span class="count">{number(fleet?.devices)} devices</span></header>
          <div class="stack">
            {platforms.map(([platform, count]) => (
              <div class="kv" key={platform}><span>{platform}</span><strong>{number(count)}</strong></div>
            ))}
            {!platforms.length && <p class="empty">No devices registered.</p>}
          </div>
        </section>

        <section class="panel">
          <header class="panel-head"><div><span class="eyebrow">Tools</span><h2>Most used</h2></div>
            <button class="btn ghost" onClick={() => navigate("/app/tools")}>Catalog</button></header>
          <div class="table-wrap"><table>
            <thead><tr><th>Tool</th><th>Calls</th><th>Failures</th><th>Avg ms</th></tr></thead>
            <tbody>{usage.slice(0, 6).map((item: any) => (
              <tr key={item.tool_name}><td><code>{item.tool_name}</code></td><td>{number(item.calls)}</td>
                <td>{number(item.failures)}</td><td>{item.calls ? Math.round(item.total_ms / item.calls) : 0}</td></tr>
            ))}</tbody>
          </table></div>
        </section>
      </div>

      {alerts.length > 0 && (
        <section class="panel">
          <header class="panel-head"><div><span class="eyebrow">Attention</span><h2>Open alerts</h2></div>
            <button class="btn ghost" onClick={() => navigate("/app/operations")}>Operations</button></header>
          <div class="stack">{alerts.slice(0, 6).map((alert: any, index: number) => (
            <article class={`alert ${alert.severity || "warning"}`} key={alert.alert_id || index}>
              <strong>{alert.component || "system"}</strong><p>{alert.message || alert.detail || ""}</p>
            </article>
          ))}</div>
        </section>
      )}
    </div>
  );
}
