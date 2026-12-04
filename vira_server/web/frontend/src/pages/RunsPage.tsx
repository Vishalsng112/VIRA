import { useEffect, useState } from "preact/hooks";
import { api } from "../api";
import { Icon } from "../components/Icon";

export function RunsPage() {
  const [runs, setRuns] = useState<any[]>([]);
  const [requests, setRequests] = useState<any[]>([]);
  const [selected, setSelected] = useState<any | null>(null);
  const [timeline, setTimeline] = useState<any[]>([]);
  const [metrics, setMetrics] = useState<any>(null);
  const [status, setStatus] = useState("all");
  const [eventFilter, setEventFilter] = useState("all");
  const [error, setError] = useState("");

  async function load() {
    setError("");
    try {
      const data = await api<{ runs: any[] }>("/api/v1/runs?limit=100");
      setRuns(data.runs || []);
    } catch (err) { setError(err instanceof Error ? err.message : "Load failed"); }
  }
  async function selectRun(run: any) {
    setSelected(run); setTimeline([]); setMetrics(null);
    try {
      const [t, m] = await Promise.all([
        api<any>(`/api/v1/runs/${encodeURIComponent(run.run_id)}/timeline`),
        api<any>(`/api/v1/runs/${encodeURIComponent(run.run_id)}/metrics`),
      ]);
      setTimeline(t.timeline || t.events || []);
      setMetrics(m.metrics || null);
      const pending = await api<{ approvals: any[] }>(`/api/v1/approvals?status=pending&run_id=${encodeURIComponent(run.run_id)}`).catch(() => ({ approvals: [] }));
      setRequests(pending.approvals || []);
    } catch (err) { setError(err instanceof Error ? err.message : "Timeline failed"); }
  }
  async function exportTimeline() {
    if (!selected) return;
    const data = await api<any>(`/api/v1/runs/${encodeURIComponent(selected.run_id)}/timeline`);
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url; link.download = `vira-run-${selected.run_id}.json`; link.click();
    URL.revokeObjectURL(url);
  }
  async function decide(approval: any, action: "approve" | "deny") {
    await api(`/api/v1/approvals/${encodeURIComponent(approval.approval_id || approval.id)}/${action}`, { method: "POST" }).catch((err) => setError(err.message));
    if (selected) await selectRun(selected);
  }
  useEffect(() => { load(); }, []);
  useEffect(() => {
    if (!selected) return;
    const timer = setInterval(() => { if (selected.status === "running" || selected.status === "queued") selectRun(selected); }, 3000);
    return () => clearInterval(timer);
  }, [selected]);

  const filtered = runs.filter((run) => status === "all" || run.status === status);
  const eventTypes = ["all", ...Array.from(new Set(timeline.map((event) => event.type)))];
  const visibleEvents = timeline.filter((event) => eventFilter === "all" || event.type === eventFilter);

  return (
    <div class="two-col runs-page">
      <section class="panel">
        <header class="panel-head"><div><span class="eyebrow">Runtime</span><h2>Run inspector</h2></div>
          <button class="icon-btn" onClick={load} aria-label="Refresh"><Icon name="refresh" /></button></header>
        <div class="toolbar wrap">
          <select value={status} onChange={(e) => setStatus((e.target as HTMLSelectElement).value)}>
            {["all", "queued", "running", "succeeded", "failed", "cancelled"].map((item) => <option key={item} value={item}>{item}</option>)}
          </select>
          <span class="count">{filtered.length} runs</span>
        </div>
        <div class="stack">
          {filtered.map((run) => (
            <button class={`list-card ${selected?.run_id === run.run_id ? "active" : ""}`} key={run.run_id} onClick={() => selectRun(run)}>
              <span class={`dot ${run.status === "succeeded" ? "active" : run.status === "failed" ? "revoked" : ""}`} />
              <span class="grow"><strong>{run.agent_id}</strong><small>{run.result || run.error || run.status}</small></span>
              <span class="badge">{run.status}</span>
            </button>
          ))}
          {!filtered.length && <p class="empty">No runs match this filter.</p>}
        </div>
      </section>

      <section class="panel">
        {selected ? (
          <>
            <header class="panel-head"><div><span class="eyebrow">{selected.agent_id}</span><h2>{selected.status}</h2></div>
              <div class="row-actions"><button class="btn ghost" onClick={exportTimeline}>Export timeline</button>
                <code>{selected.run_id.slice(0, 12)}…</code></div></header>
            {error && <p class="error-text">{error}</p>}
            <div class="kpis compact">
              <div class="kpi"><span class="kpi-label">Events</span><strong class="kpi-value">{timeline.length}</strong></div>
              <div class="kpi"><span class="kpi-label">Tool calls</span><strong class="kpi-value">{metrics?.tool_calls ?? 0}</strong></div>
              <div class="kpi"><span class="kpi-label">Messages</span><strong class="kpi-value">{metrics?.messages ?? 0}</strong></div>
              <div class="kpi"><span class="kpi-label">Approvals</span><strong class="kpi-value">{requests.length}</strong></div>
            </div>
            {requests.length > 0 && (
              <div class="stack">
                {requests.map((approval) => (
                  <article class="item-card" key={approval.approval_id || approval.id}>
                    <div class="item-head"><strong>{approval.action || approval.capability}</strong><span class="badge">{approval.status}</span></div>
                    <p>{approval.resource}</p>
                    <div class="row-actions">
                      <button class="btn ghost" onClick={() => decide(approval, "approve")}>Approve</button>
                      <button class="btn ghost danger" onClick={() => decide(approval, "deny")}>Deny</button>
                    </div>
                  </article>
                ))}
              </div>
            )}
            <div class="toolbar wrap">
              <select value={eventFilter} onChange={(e) => setEventFilter((e.target as HTMLSelectElement).value)}>
                {eventTypes.map((item) => <option key={item} value={item}>{item}</option>)}
              </select>
              <span class="count">{visibleEvents.length} events</span>
            </div>
            <div class="stack">
              {visibleEvents.map((event, index) => (
                <article class="item-card" key={index}>
                  <div class="item-head"><strong>{event.type}</strong><span class="badge">#{event.seq ?? index + 1}</span></div>
                  <pre class="config-view compact">{JSON.stringify(event.data || event, null, 2)}</pre>
                </article>
              ))}
              {!visibleEvents.length && <p class="empty">No events for this filter.</p>}
            </div>
          </>
        ) : <p class="empty">Select a run to inspect its timeline.</p>}
      </section>
    </div>
  );
}
