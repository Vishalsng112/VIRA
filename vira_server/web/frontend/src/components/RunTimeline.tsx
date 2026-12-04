export interface RunTimelineEvent {
  type: string;
  seq?: number;
  data?: Record<string, any>;
  [key: string]: any;
}

function payload(event: RunTimelineEvent): Record<string, any> {
  return event.data && typeof event.data === "object" ? event.data : event;
}

function text(value: unknown, fallback = ""): string {
  if (value === null || value === undefined || value === "") return fallback;
  return String(value);
}

function list(value: unknown): string[] {
  return Array.isArray(value) ? value.map((item) => String(item)) : [];
}

function badgeClass(kind: string) {
  if (["failed", "error", "deny", "denied", "bad"].includes(kind)) return "bad";
  if (["passed", "succeeded", "ok", "allow", "allowed"].includes(kind)) return "ok";
  return "";
}

function JsonBlock({ value }: { value: unknown }) {
  return <pre class="config-view compact">{JSON.stringify(value, null, 2)}</pre>;
}

function Summary({ event, data, status }: {
  event: RunTimelineEvent;
  data: Record<string, any>;
  status?: string;
}) {
  const title = text(data.tool || data.agent || data.goal || event.type, event.type);
  const detail = text(
    data.summary
      || data.reason
      || data.error
      || data.text
      || data.lesson
      || data.tool,
  );
  return (
    <summary>
      <span class={`trace-dot ${badgeClass(status || "") === "bad" ? "error" : "ok"}`} />
      <span class="trace-main">
        <span class="trace-title">{title}</span>
        {detail && <small class="trace-snippet">{detail.slice(0, 140)}</small>}
      </span>
      <span class={`badge ${badgeClass(status || "")}`}>{status || event.type}</span>
    </summary>
  );
}

export function RunEventCard({ event }: { event: RunTimelineEvent }) {
  const data = payload(event);
  if (event.type === "run.strategy") {
    const signals = data.signals || {};
    return (
      <article class="item-card strategy-card">
        <div class="item-head">
          <strong>Strategy selection</strong>
          <span class="badge ok">{text(data.strategy, "auto")}</span>
        </div>
        <p>{text(data.reason, "No selection reason recorded.")}</p>
        <div class="chips">
          <span class="chip">source: {text(data.source, "auto")}</span>
          <span class="chip">tools: {signals.tool_need ? "yes" : "no"}</span>
          <span class="chip">complexity: {text(signals.complexity, "low")}</span>
          <span class="chip">risk: {text(signals.risk, "low")}</span>
          <span class="chip">domains: {text(signals.domains, "0")}</span>
          <span class="chip">attachments: {text(signals.attachments, "0")}</span>
          <span class="chip">budget: {text(signals.remaining_budget, "—")}</span>
          {signals.previous_failure && <span class="chip">retry: previous failure</span>}
        </div>
        {list(signals.matched_tools).length > 0 && (
          <div class="chips">
            {list(signals.matched_tools).map((tool) => <span class="chip" key={tool}>{tool}</span>)}
          </div>
        )}
      </article>
    );
  }

  if (event.type === "run.plan") {
    const plan = data.plan || {};
    const steps = Array.isArray(plan.steps) ? plan.steps : [];
    return (
      <details class="trace-card" open>
        <Summary event={event} data={data} status={text(plan.source || "plan")} />
        <div class="trace-body">
          <span class="trace-label">Revision {text(data.revision || plan.revision, "1")}</span>
          <p>{text(plan.goal || data.goal, "No plan goal.")}</p>
          <div class="stack">
            {steps.map((step: any, index: number) => (
              <div class="kv" key={text(step.step_id, String(index))}>
                <span><strong>{text(step.step_id, `step-${index + 1}`)}</strong> · {text(step.goal)}</span>
                <span class="badge">{text(step.status, "pending")}</span>
              </div>
            ))}
          </div>
        </div>
      </details>
    );
  }

  if (event.type === "plan.step.started" || event.type === "plan.step.finished") {
    const status = text(data.status, event.type.endsWith("started") ? "running" : "done");
    return (
      <article class="item-card">
        <div class="item-head">
          <strong>{text(data.step_id, "plan step")} · {text(data.goal, "step")}</strong>
          <span class={`badge ${badgeClass(status)}`}>{status}</span>
        </div>
        {(data.result || data.error) && <p>{text(data.result || data.error)}</p>}
      </article>
    );
  }

  if (event.type === "run.review") {
    const passed = Boolean(data.passed);
    return (
      <article class={`item-card review-card ${passed ? "ok" : "bad"}`}>
        <div class="item-head">
          <strong>Review · attempt {text(data.attempt, "1")}</strong>
          <span class={`badge ${passed ? "ok" : "bad"}`}>{passed ? "passed" : "failed"}</span>
        </div>
        {data.summary && <p>{text(data.summary)}</p>}
        {list(data.issues).length > 0 && (
          <div class="issues">
            <small>Issues</small>
            <ul>{list(data.issues).map((item, index) => <li key={index}>{item}</li>)}</ul>
          </div>
        )}
        {list(data.required_fixes).length > 0 && (
          <div class="issues">
            <small>Required fixes</small>
            <ul>{list(data.required_fixes).map((item, index) => <li key={index}>{item}</li>)}</ul>
          </div>
        )}
      </article>
    );
  }

  if (event.type === "run.reflection") {
    return (
      <article class="item-card reflection-card">
        <div class="item-head">
          <strong>Reflection</strong>
          <span class="badge">attempt {text(data.attempt, "1")}</span>
        </div>
        <p><strong>Failure:</strong> {text(data.failure, "unknown")}</p>
        <p><strong>Lesson:</strong> {text(data.lesson, "none")}</p>
      </article>
    );
  }

  if (event.type === "supervisor.route") {
    const candidates = Array.isArray(data.candidates) ? data.candidates : [];
    return (
      <article class="item-card">
        <div class="item-head"><strong>Supervisor routing</strong><span class="badge">{candidates.length} candidates</span></div>
        <div class="stack">
          {candidates.map((candidate: any, index: number) => (
            <div class="kv" key={text(candidate.agent_id, String(index))}>
              <span><strong>{text(candidate.agent_id, "agent")}</strong> · {text(candidate.reason, "matched")}</span>
              <span class="badge">score {text(candidate.score, "0")}</span>
            </div>
          ))}
        </div>
      </article>
    );
  }

  if (event.type === "supervisor.result") {
    const results = Array.isArray(data.results) ? data.results : [];
    return (
      <article class="item-card">
        <div class="item-head"><strong>Supervisor results</strong><span class="badge">{results.length}</span></div>
        <div class="stack">
          {results.map((item: any, index: number) => (
            <div class="kv" key={text(item.run_id, String(index))}>
              <span><strong>{text(item.agent_id, "agent")}</strong> · {text(item.status, "unknown")}</span>
              <span class="badge">{text(item.run_id, "").slice(0, 8) || "no run"}</span>
            </div>
          ))}
        </div>
      </article>
    );
  }

  if (event.type === "approval_required" || event.type === "approval_resolved") {
    const approved = event.type === "approval_resolved" && data.approved !== false;
    return (
      <article class={`item-card ${event.type === "approval_resolved" && !approved ? "review-card bad" : "reflection-card"}`}>
        <div class="item-head">
          <strong>{event.type === "approval_required" ? "Approval required" : "Approval resolved"}</strong>
          <span class={`badge ${event.type === "approval_resolved" ? (approved ? "ok" : "bad") : ""}`}>
            {event.type === "approval_resolved" ? (approved ? "approved" : "denied") : text(data.tool, "tool")}
          </span>
        </div>
        <p>{text(data.reason, text(data.resource, "Tool approval"))}</p>
        {data.arguments && Object.keys(data.arguments).length > 0 && <pre class="config-view compact">{JSON.stringify(data.arguments, null, 2)}</pre>}
      </article>
    );
  }

  if (event.type === "tool.call" || event.type === "tool_start" || event.type === "tool_end") {
    const ok = data.ok !== false;
    const input = data.input ?? data.params ?? {};
    const output = text(data.error || data.output || data.preview, "No output preview.");
    const inputPreview = JSON.stringify(input).slice(0, 80);
    return (
      <details class="trace-card" open={!ok}>
        <summary>
          <span class={`trace-dot ${ok ? "ok" : "error"}`} />
          <span class="trace-main">
            <span class="trace-title">{text(data.tool, "tool")}</span>
            <small class="trace-snippet">input: {inputPreview}</small>
            <small class="trace-snippet">output: {output.slice(0, 120)}</small>
          </span>
          <span class={`badge ${ok ? "ok" : "bad"}`}>{ok ? "passed" : "failed"}</span>
        </summary>
        <div class="trace-body">
          <span class="trace-label">Input</span>
          <JsonBlock value={input} />
          <span class="trace-label">{ok ? "Output" : "Error"}</span>
          <pre>{output}</pre>
          {data.call_id && <small>Call {String(data.call_id).slice(0, 12)}…</small>}
        </div>
      </details>
    );
  }

  if (event.type === "llm.response") {
    const calls = Array.isArray(data.tool_calls) ? data.tool_calls : [];
    return (
      <details class="trace-card">
        <Summary event={event} data={data} status={`${text(data.model, "model")} · ${calls.length} calls`} />
        <div class="trace-body">
          <span class="trace-label">Response</span>
          <pre>{text(data.text, "(empty)")}</pre>
          <div class="chips">
            <span class="chip">input: {text(data.input_tokens, "0")}</span>
            <span class="chip">output: {text(data.output_tokens, "0")}</span>
            <span class="chip">tools: {calls.length}</span>
          </div>
        </div>
      </details>
    );
  }

  if (event.type === "run.finished" || event.type === "run.failed" || event.type === "run.cancelled") {
    return (
      <article class="item-card">
        <div class="item-head">
          <strong>{event.type.replaceAll(".", " ")}</strong>
          <span class={`badge ${event.type === "run.failed" ? "bad" : "ok"}`}>
            {data.partial ? "partial" : text(data.reason || data.error, "complete")}
          </span>
        </div>
        {(data.text || data.error) && <p>{text(data.text || data.error)}</p>}
      </article>
    );
  }

  if (event.type === "run.checkpoint") {
    return (
      <article class="item-card checkpoint-card">
        <div class="item-head">
          <strong>Checkpoint · step {text(data.step_index, "0")}</strong>
          <span class="badge">{text(data.reason, "saved")}</span>
        </div>
        <small>{text(data.strategy, "run")} · {text(data.checkpoint_id, "").slice(0, 12)}…</small>
      </article>
    );
  }

  if (event.type === "run.started" || event.type === "context.assembled") {
    return (
      <article class="item-card">
        <div class="item-head"><strong>{event.type.replaceAll(".", " ")}</strong><span class="badge">{text(data.strategy || data.agent, "")}</span></div>
        <div class="chips">
          {data.agent && <span class="chip">{text(data.agent)}</span>}
          {data.strategy && <span class="chip">{text(data.strategy)}</span>}
          {data.messages !== undefined && <span class="chip">{text(data.messages)} messages</span>}
          {data.knowledge !== undefined && <span class="chip">{text(data.knowledge)} knowledge</span>}
        </div>
      </article>
    );
  }

  return (
    <details class="trace-card">
      <Summary event={event} data={data} />
      <div class="trace-body"><JsonBlock value={data} /></div>
    </details>
  );
}
