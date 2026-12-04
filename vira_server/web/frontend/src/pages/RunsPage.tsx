import { useEffect, useState } from "preact/hooks";
import { api } from "../api";
import { Icon } from "../components/Icon";
import { RunEventCard } from "../components/RunTimeline";

export function RunsPage() {
  const [runs, setRuns] = useState<any[]>([]);
  const [requests, setRequests] = useState<any[]>([]);
  const [selected, setSelected] = useState<any | null>(null);
  const [timeline, setTimeline] = useState<any[]>([]);
  const [metrics, setMetrics] = useState<any>(null);
  const [checkpoints, setCheckpoints] = useState<any[]>([]);
  const [effects, setEffects] = useState<any[]>([]);
  const [branchBusy, setBranchBusy] = useState(false);
  const [effectBusy, setEffectBusy] = useState<string | null>(null);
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
    setSelected(run); setTimeline([]); setMetrics(null); setCheckpoints([]); setEffects([]);
    try {
      const [t, m, c, e] = await Promise.all([
        api<any>(`/api/v1/runs/${encodeURIComponent(run.run_id)}/timeline`),
        api<any>(`/api/v1/runs/${encodeURIComponent(run.run_id)}/metrics`),
        api<any[]>(`/api/v1/runs/${encodeURIComponent(run.run_id)}/checkpoints`).catch(() => []),
        api<any[]>(`/api/v1/tools/effects?run_id=${encodeURIComponent(run.run_id)}`).catch(() => []),
      ]);
      setTimeline(t.timeline || t.events || []);
      setMetrics(m.metrics || null);
      setCheckpoints(Array.isArray(c) ? c : []);
      setEffects(Array.isArray(e) ? e : []);
      const pending = await api<{ approvals: any[] }>(`/api/v1/approvals?status=pending&run_id=${encodeURIComponent(run.run_id)}`).catch(() => ({ approvals: [] }));
      setRequests(pending.approvals || []);
    } catch (err) { setError(err instanceof Error ? err.message : "Timeline failed"); }
  }
  async function branchFromCheckpoint(checkpoint: any) {
    if (!selected || branchBusy) return;
    const message = prompt("Instruction for the branched run:", "Continue from this checkpoint");
    if (message === null) return;
    if (!message.trim()) return;
    setBranchBusy(true); setError("");
    try {
      const branched = await api<any>(
        `/api/v1/runs/${encodeURIComponent(selected.run_id)}/checkpoints/${encodeURIComponent(checkpoint.checkpoint_id)}/branch`,
        { method: "POST", body: JSON.stringify({ message: message.trim() }) },
      );
      await load();
      await selectRun(branched);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Branch failed");
    } finally {
      setBranchBusy(false);
    }
  }

  async function undoEffect(effect: any) {
    if (!selected || effectBusy) return;
    if (!confirm(`Undo ${effect.tool_name} on ${effect.target || "this effect"}?`)) return;
    setEffectBusy(effect.effect_id); setError("");
    try {
      const result = await api<any>(
        `/api/v1/tools/effects/${encodeURIComponent(effect.effect_id)}/undo`,
        { method: "POST" },
      );
      if (!result.undone) setError(result.detail || "Effect could not be undone");
      await selectRun(selected);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Undo failed");
    } finally {
      setEffectBusy(null);
    }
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
              <div class="row-actions">
                {metrics?.strategy && <span class="badge ok">{metrics.strategy}</span>}
                <button class="btn ghost" onClick={exportTimeline}>Export timeline</button>
                <code>{selected.run_id.slice(0, 12)}…</code>
              </div></header>
            {error && <p class="error-text">{error}</p>}
            <div class="kpis compact">
              <div class="kpi"><span class="kpi-label">Steps</span><strong class="kpi-value">{metrics?.model_calls ?? 0}</strong></div>
              <div class="kpi"><span class="kpi-label">Tool calls</span><strong class="kpi-value">{metrics?.tool_calls ?? 0}</strong></div>
              <div class="kpi"><span class="kpi-label">Tool failures</span><strong class="kpi-value">{metrics?.tool_failures ?? 0}</strong></div>
              <div class="kpi"><span class="kpi-label">Retries</span><strong class="kpi-value">{metrics?.retries ?? 0}</strong></div>
              <div class="kpi"><span class="kpi-label">Reviews</span><strong class="kpi-value">{metrics?.reviews ?? 0}</strong></div>
              <div class="kpi"><span class="kpi-label">Tokens</span><strong class="kpi-value">{metrics?.total_tokens ?? 0}</strong></div>
              <div class="kpi"><span class="kpi-label">Checkpoints</span><strong class="kpi-value">{checkpoints.length}</strong></div>
              <div class="kpi"><span class="kpi-label">Effects</span><strong class="kpi-value">{effects.length}</strong></div>
            </div>
            {metrics?.strategy_reason && (
              <p class="muted"><strong>Why {metrics.strategy}:</strong> {metrics.strategy_reason}</p>
            )}
            {effects.length > 0 && (
              <section class="checkpoint-panel">
                <div class="section-head"><h3>Tool effects</h3><span>{effects.length}</span></div>
                <div class="stack">
                  {effects.map((effect) => (
                    <article class="item-card checkpoint-card" key={effect.effect_id}>
                      <div class="item-head">
                        <strong>{effect.tool_name} · {effect.action}</strong>
                        <span class={`badge ${effect.status === "undone" ? "ok" : effect.reversible ? "" : "bad"}`}>{effect.status}{effect.reversible ? " · reversible" : " · irreversible"}</span>
                      </div>
                      <small>{effect.target || "no target"} · {effect.created_at ? new Date(effect.created_at).toLocaleString() : ""}</small>
                      {effect.status !== "undone" && effect.reversible && (
                        <div class="row-actions">
                          <button class="btn ghost" disabled={effectBusy === effect.effect_id} onClick={() => undoEffect(effect)}>{effectBusy === effect.effect_id ? "Undoing…" : "Undo"}</button>
                        </div>
                      )}
                    </article>
                  ))}
                </div>
              </section>
            )}
            {checkpoints.length > 0 && (
              <section class="checkpoint-panel">
                <div class="section-head"><h3>Checkpoints</h3><span>{checkpoints.length}</span></div>
                <div class="stack">
                  {checkpoints.map((checkpoint) => (
                    <article class="item-card checkpoint-card" key={checkpoint.checkpoint_id}>
                      <div class="item-head">
                        <strong>Step {checkpoint.step_index} · {checkpoint.reason.replaceAll("_", " ")}</strong>
                        <span class="badge">{checkpoint.strategy || "run"}</span>
                      </div>
                      <small>{checkpoint.created_at ? new Date(checkpoint.created_at).toLocaleString() : ""} · {checkpoint.messages?.length || 0} messages · {checkpoint.steps?.length || 0} tool steps</small>
                      <div class="row-actions">
                        <button class="btn ghost" disabled={branchBusy} onClick={() => branchFromCheckpoint(checkpoint)}>Branch from here</button>
                      </div>
                    </article>
                  ))}
                </div>
              </section>
            )}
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
                <div key={`${event.type}-${event.seq ?? index}`}>
                  <RunEventCard event={event} />
                </div>
              ))}
              {!visibleEvents.length && <p class="empty">No events for this filter.</p>}
            </div>
          </>
        ) : <p class="empty">Select a run to inspect its timeline.</p>}
      </section>
    </div>
  );
}
