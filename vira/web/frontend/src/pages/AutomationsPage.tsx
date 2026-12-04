import { useEffect, useState } from "preact/hooks";
import { api } from "../api";
import { Icon } from "../components/Icon";
import type { Principal } from "../types";

type Tab = "workflows" | "schedules" | "jobs";

export function AutomationsPage({ user }: { user: Principal }) {
  const [tab, setTab] = useState<Tab>("workflows");
  const [workflows, setWorkflows] = useState<any[]>([]);
  const [schedules, setSchedules] = useState<any[]>([]);
  const [jobs, setJobs] = useState<any[]>([]);
  const [stats, setStats] = useState<Record<string, number>>({});
  const [agents, setAgents] = useState<any[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [workflowSteps, setWorkflowSteps] = useState('[{"task":"Describe the first step"}]');

  async function load() {
    setError("");
    try {
      if (tab === "workflows") setWorkflows((await api<{ workflows: any[] }>("/api/v1/workflows")).workflows || []);
      if (tab === "schedules") setSchedules((await api<{ schedules: any[] }>("/api/v1/agent-schedules")).schedules || []);
      if (tab === "jobs") {
        const data = await api<{ stats: Record<string, number>; jobs: any[] }>("/api/v1/admin/jobs?limit=100");
        setStats(data.stats || {}); setJobs(data.jobs || []);
      }
    } catch (err) { setError(err instanceof Error ? err.message : "Load failed"); }
  }
  useEffect(() => { load(); }, [tab]);
  useEffect(() => {
    api<{ agents: any[] }>("/api/v1/chat/agents").then((data) => setAgents(data.agents || [])).catch(() => undefined);
  }, []);

  async function workflowAction(id: string, action: "resume" | "cancel") {
    await api(`/api/v1/workflows/${encodeURIComponent(id)}/${action}`, { method: "POST" }).catch((err) => setError(err.message));
    await load();
  }
  async function scheduleAction(id: string, action: "run" | "toggle" | "delete", enabled = true) {
    if (action === "run") await api(`/api/v1/agent-schedules/${id}/run`, { method: "POST" }).catch((err) => setError(err.message));
    if (action === "toggle") await api(`/api/v1/agent-schedules/${id}`, { method: "PATCH", body: JSON.stringify({ enabled: !enabled }) }).catch((err) => setError(err.message));
    if (action === "delete" && confirm("Delete this schedule?")) await api(`/api/v1/agent-schedules/${id}`, { method: "DELETE" }).catch((err) => setError(err.message));
    await load();
  }
  async function createWorkflow(event: Event) {
    event.preventDefault();
    try {
      const steps = JSON.parse(workflowSteps || "[]");
      await api("/api/v1/workflows", { method: "POST", body: JSON.stringify({ steps, input: {} }) });
      setNotice("Workflow created."); await load();
    } catch (err) { setError(err instanceof Error ? err.message : "Workflow create failed"); }
  }
  async function createSchedule(event: Event) {
    event.preventDefault();
    const form = event.currentTarget as HTMLFormElement;
    const values = Object.fromEntries(new FormData(form).entries());
    const type = String(values.schedule_type || "daily");
    try {
      await api("/api/v1/agent-schedules", { method: "POST", body: JSON.stringify({
        agent_id: values.agent_id, name: values.name, message: values.message,
        schedule_type: type,
        time_of_day: type === "interval" ? null : values.time_of_day || "08:00",
        interval_minutes: type === "interval" ? Number(values.interval_minutes || 60) : null,
        weekday: type === "weekly" ? Number(values.weekday || 0) : null,
        timezone: values.timezone || "UTC",
      }) });
      form.reset(); setNotice("Schedule created."); await load();
    } catch (err) { setError(err instanceof Error ? err.message : "Create failed"); }
  }

  return (
    <div class="page">
      <div class="tabs">
        {(["workflows", "schedules", "jobs"] as Tab[]).map((item) => (
          (item !== "jobs" || user.roles.includes("admin")) && <button key={item} class={tab === item ? "active" : ""} onClick={() => setTab(item)}>{item}</button>
        ))}
      </div>
      <div class="toolbar"><button class="btn ghost" onClick={load} aria-label="Refresh"><Icon name="refresh" />Refresh</button>
        <span class="count">{tab === "workflows" ? workflows.length : tab === "schedules" ? schedules.length : jobs.length}</span></div>
      {error && <p class="error-text">{error}</p>}
      {notice && <p class="notice success">{notice}</p>}

      {tab === "workflows" && (
        <>
        <details class="panel disclosure"><summary><Icon name="plus" />Create workflow</summary>
          <form class="form" onSubmit={createWorkflow}>
            <label class="field"><span>Steps JSON</span><textarea class="editor compact" value={workflowSteps} onInput={(e) => setWorkflowSteps((e.target as HTMLTextAreaElement).value)} /></label>
            <button class="btn primary" type="submit">Create workflow</button>
          </form>
        </details>
        <div class="stack">
          {workflows.map((workflow) => (
            <article class="item-card" key={workflow.id}>
              <div class="item-head"><strong>{workflow.name || `Workflow ${workflow.id?.slice(0, 8) || ""}`}</strong><span class={`badge ${workflow.status === "completed" || workflow.status === "succeeded" ? "ok" : workflow.status === "failed" ? "bad" : ""}`}>{workflow.status}</span>
                <code>{String(workflow.id || "").slice(0, 8)}</code></div>
              <small>{workflow.error || `${workflow.steps?.length ?? "?"} steps`} · {workflow.created_at ? new Date(workflow.created_at).toLocaleString() : "—"}</small>
              <div class="row-actions">
                <button class="btn ghost" onClick={() => workflowAction(workflow.id, "resume")}>Resume</button>
                <button class="btn ghost danger" onClick={() => workflowAction(workflow.id, "cancel")}>Cancel</button>
              </div>
            </article>
          ))}
          {!workflows.length && <p class="empty">No workflows yet.</p>}
        </div>
        </>
      )}

      {tab === "schedules" && (
        <>
          <details class="panel disclosure"><summary><Icon name="plus" />Create schedule</summary>
            <form class="form" onSubmit={createSchedule}>
              <div class="form-row">
                <label class="field grow"><span>Agent</span><select name="agent_id" required>{agents.map((agent) => <option key={agent.id} value={agent.id}>{agent.name}</option>)}</select></label>
                <label class="field grow"><span>Name</span><input name="name" required placeholder="Daily check-in" /></label>
              </div>
              <label class="field"><span>Instruction</span><textarea name="message" rows={2} required placeholder="Summarise anything I should know today." /></label>
              <div class="form-row">
                <label class="field grow"><span>Repeat</span><select name="schedule_type"><option value="daily">Daily</option><option value="weekly">Weekly</option><option value="interval">Interval</option></select></label>
                <label class="field grow"><span>Time</span><input name="time_of_day" type="time" value="08:00" /></label>
                <label class="field grow"><span>Interval minutes</span><input name="interval_minutes" type="number" min="1" value="60" /></label>
                <label class="field grow"><span>Timezone</span><input name="timezone" value="UTC" /></label>
              </div>
              <button class="btn primary">Create schedule</button>
            </form>
          </details>
          <div class="stack">
            {schedules.map((schedule) => (
              <article class="item-card" key={schedule.id}>
                <div class="item-head"><strong>{schedule.name}</strong><span class={`badge ${schedule.enabled ? "ok" : ""}`}>{schedule.enabled ? "active" : "paused"}</span>
                  <code>{schedule.agent_id}</code></div>
                <p>{schedule.message}</p>
                <small>{schedule.schedule_type} · {schedule.time_of_day || `${schedule.interval_minutes} min`} · {schedule.timezone} · next {schedule.next_run_at ? new Date(schedule.next_run_at).toLocaleString() : "—"}</small>
                <div class="row-actions">
                  <button class="btn ghost" onClick={() => scheduleAction(schedule.id, "run")}>Run</button>
                  <button class="btn ghost" onClick={() => scheduleAction(schedule.id, "toggle", schedule.enabled)}>{schedule.enabled ? "Pause" : "Resume"}</button>
                  <button class="btn ghost danger" onClick={() => scheduleAction(schedule.id, "delete")}>Delete</button>
                </div>
              </article>
            ))}
            {!schedules.length && <p class="empty">No schedules yet.</p>}
          </div>
        </>
      )}

      {tab === "jobs" && (
        <>
          <div class="kpis">
            {["pending", "running", "done", "dead"].map((key) => (
              <div class="kpi" key={key}><span class="kpi-label">{key}</span><strong class="kpi-value">{stats[key] ?? 0}</strong></div>
            ))}
          </div>
          <div class="table-wrap"><table><thead><tr><th>Kind</th><th>Status</th><th>Attempts</th><th>Error</th><th>Updated</th></tr></thead>
            <tbody>{jobs.map((job) => (
              <tr key={job.id}><td><code>{job.kind}</code></td><td><span class={`badge ${job.status === "done" ? "ok" : job.status === "dead" ? "bad" : ""}`}>{job.status}</span></td>
                <td>{job.attempts}/{job.max_attempts}</td><td>{job.last_error || "—"}</td><td>{new Date(job.updated_at).toLocaleString()}</td></tr>
            ))}</tbody></table>{!jobs.length && <p class="empty">No jobs in the queue.</p>}</div>
        </>
      )}
    </div>
  );
}
