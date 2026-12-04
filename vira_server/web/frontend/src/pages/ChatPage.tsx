import { useEffect, useRef, useState } from "preact/hooks";
import { api, ApiError, streamChat } from "../api";
import { Icon } from "../components/Icon";
import { renderMarkdown } from "../markdown";
import { navigate, usePathname } from "../router";
import { useActiveOrganization } from "../org";
import type { AgentSummary, Conversation, Message, PendingApproval, TraceEvent } from "../types";

function pathConversation(): string | null {
  const parts = location.pathname.split("/").filter(Boolean);
  return parts[0] === "app" && parts[1] === "chat" && parts[2] ? decodeURIComponent(parts[2]) : null;
}

function author(role: string): string {
  if (role === "user") return "You";
  if (role === "assistant") return "VIRA";
  return role;
}

function ApprovalCard({ approval, busy, onDecide }: {
  approval: PendingApproval;
  busy: boolean;
  onDecide: (id: string, approved: boolean, scope: string,
             resourceScope: string, delegate: boolean) => void;
}) {
  const folder = approval.proposal?.folder
    && approval.proposal.folder !== approval.proposal.exact
    ? approval.proposal.folder : "";
  const [scope, setScope] = useState("run");
  const [delegate, setDelegate] = useState(false);
  const [resourceScope, setResourceScope] = useState(folder ? "folder" : "exact");
  useEffect(() => {
    setResourceScope(folder ? "folder" : "exact");
  }, [folder]);
  const projectId = approval.context?.project_id
    || approval.context?.workspace_id;
  const scopeLabel = scope === "run" ? "This run"
    : scope === "conversation" ? "This conversation"
      : scope === "project" ? "This project"
        : scope === "persistent" ? "Always" : "This call only";
  const coverage = scope === "call"
    ? "This call only"
    : `${scopeLabel} · ${resourceScope === "folder" && folder
      ? folder
      : approval.proposal?.exact || "this resource"}`;
  return (
    <article class="approval-card">
      <div class="approval-top">
        <strong>{approval.tool_name}</strong>
        <span class="badge">{approval.action || "execute"}</span>
      </div>
      <p>{approval.reason || "This tool call needs your approval before it can run."}</p>
      {approval.arguments && Object.keys(approval.arguments).length > 0 && (
        <pre>{JSON.stringify(approval.arguments, null, 2)}</pre>
      )}
      <div class="approval-scope-row">
        <label class="field"><span>Approval scope</span>
          <select value={scope}
            onInput={(event) => setScope((event.target as HTMLSelectElement).value)}>
            <option value="run">This run</option>
            {approval.context?.conversation_id && (
              <option value="conversation">This conversation</option>
            )}
            {projectId && <option value="project">This project</option>}
            <option value="persistent">Always</option>
            <option value="call">This call only</option>
          </select>
        </label>
        {folder && scope === "run" && (
          <label class="field"><span>Resource</span>
            <select value={resourceScope}
              onInput={(event) => setResourceScope((event.target as HTMLSelectElement).value)}>
              <option value="folder">Folder</option>
              <option value="exact">Exact resource</option>
            </select>
          </label>
        )}
      </div>
      {scope !== "call" && (
        <label class="check-row">
          <input type="checkbox" checked={delegate}
            onChange={(event) => setDelegate((event.target as HTMLInputElement).checked)} />
          <span>Include delegated agents</span>
        </label>
      )}
      <small class="approval-cover">Covers: {coverage}</small>
      {approval.expires_at && (
        <small>Expires {new Date(approval.expires_at).toLocaleTimeString()}</small>
      )}
      <div class="approval-actions">
        <button type="button" class="btn primary" disabled={busy}
          onClick={() => onDecide(approval.id, true, scope, resourceScope, delegate)}>Approve</button>
        <button type="button" class="btn danger" disabled={busy}
          onClick={() => onDecide(approval.id, false, scope, resourceScope, delegate)}>Reject</button>
      </div>
    </article>
  );
}

export function ChatPage() {
  const activeOrganization = useActiveOrganization();
  const path = usePathname();
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [agents, setAgents] = useState<AgentSummary[]>([]);
  const [agentId, setAgentId] = useState<string>("");
  const [activeId, setActiveId] = useState<string | null>(pathConversation());
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [attachment, setAttachment] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [trace, setTrace] = useState<TraceEvent[]>([]);
  const [runId, setRunId] = useState<string | null>(null);
  const [runStatus, setRunStatus] = useState<string | null>(null);
  const [metrics, setMetrics] = useState<any>(null);
  const [approvals, setApprovals] = useState<PendingApproval[]>([]);
  const [approvalBusy, setApprovalBusy] = useState<string | null>(null);
  const [approvalError, setApprovalError] = useState("");
  const [error, setError] = useState("");
  const [historyOpen, setHistoryOpen] = useState(true);
  const abortRef = useRef<AbortController | null>(null);
  const lastTraceRun = useRef<string>("");
  const skipPathLoad = useRef(false);
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const resolvedApprovals = useRef<Set<string>>(new Set());

  async function loadConversations() {
    const data = await api<{ conversations: Conversation[] }>("/api/v1/conversations?limit=50");
    setConversations(data.conversations || []);
  }

  async function loadApprovals(id: string) {
    try {
      const data = await api<{ approvals: PendingApproval[] }>(
        `/api/v1/approvals?status=pending&run_id=${encodeURIComponent(id)}`);
      setApprovals((data.approvals || []).filter(
        (item) => !resolvedApprovals.current.has(item.id)));
    } catch {
      // Keep the current approval cards if the queue cannot be refreshed.
    }
  }

  async function loadRun(id: string, replaceTrace = true) {
    setRunId(id);
    try {
      const [timeline, summary, pending] = await Promise.all([
        api<any>(`/api/v1/runs/${encodeURIComponent(id)}/timeline`),
        api<any>(`/api/v1/runs/${encodeURIComponent(id)}/metrics`),
        api<{ approvals: PendingApproval[] }>(
          `/api/v1/approvals?status=pending&run_id=${encodeURIComponent(id)}`)
          .catch(() => ({ approvals: [] })),
      ]);
      setRunStatus(timeline.run?.status || "succeeded");
      if (replaceTrace) {
        lastTraceRun.current = id;
        setTrace((timeline.timeline || [])
          .filter((event: any) => !["metrics", "assistant_delta"].includes(event.type))
          .map((event: any) => ({
            ...(event.data || {}), type: event.type, seq: event.seq,
          })));
      }
      setMetrics(summary.metrics || null);
      setApprovals((pending.approvals || []).filter(
        (item) => !resolvedApprovals.current.has(item.id)));
    } catch {
      setMetrics(null);
    }
  }

  async function decideApproval(id: string, approved: boolean,
                                scope = "run", resourceScope = "folder",
                                delegate = false) {
    setApprovalBusy(id);
    setApprovalError("");
    try {
      await api(`/api/v1/approvals/${encodeURIComponent(id)}`, {
        method: "POST",
        body: JSON.stringify({
          approved, scope, resource_scope: resourceScope, delegate,
        }),
      });
      resolvedApprovals.current.add(id);
      setApprovals((list) => list.filter((item) => item.id !== id));
      setRunStatus("running");
    } catch (err) {
      setApprovalError(err instanceof ApiError ? err.message : "Approval failed");
      if (err instanceof ApiError && err.status === 409) {
        resolvedApprovals.current.add(id);
        setApprovals((list) => list.filter((item) => item.id !== id));
      }
    } finally {
      setApprovalBusy(null);
    }
  }

  async function loadMessages(id: string) {
    setActiveId(id);
    resolvedApprovals.current.clear();
    try {
      const data = await api<{ messages: Message[] }>(`/api/v1/conversations/${encodeURIComponent(id)}/messages?limit=100`);
      const list = data.messages || [];
      setMessages(list);
      const lastRun = [...list].reverse().find((item) => item.run_id)?.run_id;
      const waiting = await api<{ runs: any[] }>(
        "/api/v1/runs?status=awaiting_approval&limit=20")
        .catch(() => ({ runs: [] }));
      const pendingRun = waiting.runs.find(
        (run: any) => run.conversation_id === id)?.id;
      if (pendingRun) await loadRun(pendingRun);
      else if (lastRun) await loadRun(lastRun);
      else {
        setTrace([]); lastTraceRun.current = ""; setRunId(null); setRunStatus(null); setMetrics(null);
        setApprovals([]);
      }
    } catch { setMessages([]); }
  }

  useEffect(() => {
    loadConversations().catch(() => undefined);
    api<{ agents: AgentSummary[]; default?: string }>("/api/v1/chat/agents")
      .then((data) => {
        setAgents(data.agents || []);
        if (!agentId && data.default) setAgentId(data.default);
      }).catch(() => undefined);
  }, []);

  useEffect(() => {
    if (skipPathLoad.current) { skipPathLoad.current = false; return; }
    const id = pathConversation();
    if (id && id !== activeId) loadMessages(id);
    if (!id) { setActiveId(null); setMessages([]); }
  }, [path]);

  useEffect(() => {
    const list = bottomRef.current?.parentElement;
    if (list) list.scrollTo({ top: list.scrollHeight, behavior: "smooth" });
  }, [messages]);

  useEffect(() => {
    if (!busy || !runId) return;
    // The stream normally delivers approval_required immediately. Poll as a
    // fallback so a delayed or missed event can never leave a run blocked
    // without a visible decision.
    const timer = setInterval(() => { loadApprovals(runId); }, 3000);
    return () => clearInterval(timer);
  }, [busy, runId]);

  async function newChat() {
    abortRef.current?.abort();
    setActiveId(null); setMessages([]); setTrace([]); lastTraceRun.current = ""; setError("");
    setRunId(null); setRunStatus(null); setMetrics(null);
    setApprovals([]); setApprovalError("");
    resolvedApprovals.current.clear();
    navigate("/app/chat");
  }

  async function deleteAllConversations() {
    if (!confirm("Delete all conversations? This cannot be undone.")) return;
    await api("/api/v1/conversations", { method: "DELETE" });
    await newChat();
    await loadConversations();
  }

  async function removeConversation(id: string) {
    if (!confirm("Delete this conversation?")) return;
    await api(`/api/v1/conversations/${encodeURIComponent(id)}`, { method: "DELETE" });
    if (id === activeId) await newChat();
    await loadConversations();
  }

  async function stop() {
    abortRef.current?.abort();
    if (runId) await api(`/api/v1/runs/${encodeURIComponent(runId)}/cancel`, { method: "POST" }).catch(() => undefined);
    setBusy(false); setRunId(null);
    setApprovals([]); setApprovalError("");
    resolvedApprovals.current.clear();
  }

  async function send(event?: Event) {
    event?.preventDefault();
    const text = input.trim();
    if (!text || busy) return;
    setInput(""); setError(""); setBusy(true);
    setRunId(null); setRunStatus("running"); setMetrics(null);
    setApprovals([]); setApprovalError("");
    resolvedApprovals.current.clear();
    let conversationId = activeId;
    let latestRun: string | null = null;
    try {
      if (!conversationId) {
        const created = await api<Conversation>("/api/v1/conversations", {
          method: "POST", body: JSON.stringify({ title: text.slice(0, 56) }),
        });
        conversationId = created.id;
        setActiveId(conversationId);
        skipPathLoad.current = true;
        navigate(`/app/chat/${conversationId}`, true);
        await loadConversations();
      }
      const userMessage: Message = { id: `local-user-${Date.now()}`, role: "user", content: text, created_at: new Date().toISOString() };
      const assistantId = `local-assistant-${Date.now()}`;
      setMessages((list) => [...list, userMessage, { id: assistantId, role: "assistant", content: "", created_at: new Date().toISOString() }]);

      const controller = new AbortController();
      abortRef.current = controller;
      let answer = "";
      let streamed = "";
      let attachments: any[] = [];
      if (attachment) {
        const bytes = new Uint8Array(await attachment.arrayBuffer());
        let binary = "";
        bytes.forEach((byte) => { binary += String.fromCharCode(byte); });
        attachments = [{
          filename: attachment.name,
          content_type: attachment.type || "application/octet-stream",
          content_base64: btoa(binary),
        }];
      }
      setAttachment(null);
      await streamChat({
        conversation_id: conversationId,
        message: text,
        agent_id: agentId || null,
        organization_id: activeOrganization || null,
        attachments,
      }, (event) => {
        if (event.run_id) {
          if (lastTraceRun.current !== event.run_id) {
            lastTraceRun.current = event.run_id;
            setTrace((list) => [...list, { type: "run_separator", run_id: event.run_id }]);
          }
          latestRun = event.run_id;
          setRunId(event.run_id);
        }
        if (event.type === "approval_required" && event.approval_id) {
          const approvalId = String(event.approval_id);
          resolvedApprovals.current.delete(approvalId);
          setRunStatus("awaiting_approval");
          setApprovalError("");
          setApprovals((list) => {
            const approval: PendingApproval = {
              id: approvalId,
              run_id: event.run_id,
              tool_name: String(event.tool || "tool"),
              action: String(event.action || "execute"),
              reason: String(event.reason || ""),
              arguments: {},
              proposal: event.proposal || null,
              context: event.context || null,
              expires_at: event.expires_at || null,
            };
            return [...list.filter((item) => item.id !== approval.id), approval];
          });
          if (event.run_id) loadApprovals(event.run_id);
        } else if (event.type === "approval_resolved") {
          const approvalId = String(event.approval_id || "");
          if (approvalId) resolvedApprovals.current.add(approvalId);
          setApprovals((list) => list.filter((item) => item.id !== approvalId));
          setRunStatus("running");
        }
        if (!["assistant_delta", "metrics"].includes(event.type)) {
          const { type, ...data } = event;
          setTrace((list) => [...list, { type, ...data }].slice(-300));
        }
        if (event.type === "assistant_delta") {
          streamed += event.text || "";
          setMessages((list) => list.map((item) => item.id === assistantId ? { ...item, content: streamed } : item));
        } else if (event.type === "done") {
          answer = event.response || streamed;
          setMessages((list) => list.map((item) => item.id === assistantId ? { ...item, content: answer } : item));
        } else if (event.type === "error") {
          throw new Error(event.message || event.detail || "Run failed");
        }
      }, controller.signal);
      if (latestRun) await loadRun(latestRun, false);
    } catch (err) {
      const message = err instanceof Error ? err.message : "Request failed";
      if (message !== "The operation was aborted.") setError(message);
      if (latestRun) await loadRun(latestRun, false);
    } finally {
      setBusy(false);
      abortRef.current = null;
    }
  }

  return (
    <div class={`chat-layout ${historyOpen ? "" : "history-collapsed"}`}>
      {approvals.length > 0 && (
        <div class="approval-scrim">
          <section class="approval-dialog" role="dialog" aria-modal="true"
            aria-label="Tool approval required">
            <header class="approval-dialog-head">
              <div>
                <span class="eyebrow">Approval required</span>
                <h2>{approvals.length === 1
                  ? "Allow this tool call?"
                  : `${approvals.length} tool calls need approval`}</h2>
              </div>
              <span class="badge">{approvals.length} pending</span>
            </header>
            {approvalError && <p class="approval-error">{approvalError}</p>}
            <div class="approval-dialog-list">
              {approvals.map((approval) => (
                <ApprovalCard key={approval.id} approval={approval}
                  busy={approvalBusy === approval.id} onDecide={decideApproval} />
              ))}
            </div>
          </section>
        </div>
      )}
      <aside class="chat-list">
        <button class="btn primary wide" onClick={newChat} aria-label="Add"><Icon name="plus" />New chat</button>
        <div class="chat-list-head"><span>Conversations</span>
          <span>{conversations.length}</span>
          {conversations.length > 0 && <button class="text-btn danger" onClick={deleteAllConversations}>Clear all</button>}
        </div>
        <div class="conversation-list">
          {conversations.map((conversation) => (
            <div key={conversation.id} class={`conversation ${conversation.id === activeId ? "active" : ""}`}>
              <button class="conversation-main" onClick={() => { navigate(`/app/chat/${conversation.id}`); loadMessages(conversation.id); }}>
                <Icon name="chat" size={15} /><span>{conversation.title || "Untitled"}</span>
              </button>
              <button class="icon-btn tiny" title="Delete" onClick={() => removeConversation(conversation.id)}><Icon name="trash" size={14} /></button>
            </div>
          ))}
          {!conversations.length && <p class="empty">No conversations yet.</p>}
        </div>
      </aside>
      <section class="chat-main">
        <div class="chat-head">
          <button class="icon-btn history-toggle" aria-label={historyOpen ? "Collapse conversation history" : "Expand conversation history"}
            aria-expanded={historyOpen} onClick={() => setHistoryOpen((value) => !value)}><Icon name="chevron" /></button>
          <div class="chat-head-title"><span class="eyebrow">Workspace</span><h2>{conversations.find((item) => item.id === activeId)?.title || "New conversation"}</h2></div>
          <div class="chat-head-actions">
            {activeId && <button class="btn ghost danger" onClick={() => removeConversation(activeId)}>Delete chat</button>}
            <label class="agent-picker"><span>Agent</span>
              <select value={agentId} onChange={(event) => setAgentId((event.target as HTMLSelectElement).value)}>
                {agents.map((agent) => <option key={agent.id} value={agent.id}>{agent.name}</option>)}
              </select>
            </label>
          </div>
        </div>
        <div class="message-list">
          {!messages.length && (
            <div class="welcome">
              <span class="welcome-mark">V</span>
              <h2>How can I help?</h2>
              <p>Ask about your devices, notes, code or the server. Tool calls and approvals appear in the inspector.</p>
              <div class="suggestions">
                {["Summarise my day", "What is my server health?", "Search my knowledge base", "Show recent agent runs"].map((text) => (
                  <button key={text} class="suggestion" onClick={() => setInput(text)}>{text}</button>
                ))}
              </div>
            </div>
          )}
          {messages.map((message) => (
            <article key={message.id} class={`message ${message.role}`}>
              <div class="message-author"><span class={`avatar small ${message.role}`}>{message.role === "user" ? "Y" : "V"}</span>{author(message.role)}</div>
              {message.role === "assistant"
                ? <div class="answer" dangerouslySetInnerHTML={{ __html: renderMarkdown(message.content || "…") }} />
                : <div class="answer plain">{message.content}</div>}
            </article>
          ))}
          <div ref={bottomRef} />
        </div>
        {error && <div class="inline-error">{error}</div>}
        <form class="composer" onSubmit={send}>
          <textarea value={input} rows={1} placeholder="Message VIRA…"
            onInput={(event) => {
              const target = event.target as HTMLTextAreaElement;
              setInput(target.value);
              target.style.height = "auto"; target.style.height = `${Math.min(180, target.scrollHeight)}px`;
            }}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); send(); }
            }} />
          <div class="composer-actions">
            <span class="hint">Enter to send · Shift+Enter for newline</span>
            {attachment && <span class="badge">{attachment.name}<button type="button" class="icon-btn tiny"
              onClick={() => setAttachment(null)}>×</button></span>}
            <label class="btn ghost attach-btn" title="Attach a file">
              <Icon name="plus" />
              <input type="file" hidden onChange={(event) => {
                const files = (event.target as HTMLInputElement).files;
                setAttachment(files?.[0] || null);
              }} />
            </label>
            {busy ? <button type="button" class="btn danger" onClick={stop}><Icon name="stop" />Stop</button>
              : <button type="submit" class="btn primary" disabled={!input.trim()}><Icon name="send" />Send</button>}
          </div>
        </form>
      </section>
      <aside class="inspector">
        <div class="inspector-head">
          <div><span class="eyebrow">Run inspector</span><small>Tool calls, inputs and outputs</small></div>
          <span class={`status ${approvals.length ? "warn" : busy ? "warn" : runStatus === "failed" ? "bad" : runStatus ? "ok" : ""}`}><i />{approvals.length ? "Approval needed" : busy ? "Running" : runStatus || "Idle"}</span>
        </div>
        {runId && <div class="kv"><span>Run</span><code>{runId.slice(0, 12)}…</code></div>}
        {metrics && (
          <div class="inspector-kpis">
            <div><span>Steps</span><strong>{metrics.steps ?? 0}</strong></div>
            <div><span>Tools</span><strong>{metrics.tool_calls ?? 0}</strong></div>
            <div><span>Tokens</span><strong>{metrics.total_tokens ?? 0}</strong></div>
            <div><span>TTFT</span><strong>{metrics.ttft_ms != null ? `${metrics.ttft_ms}ms` : "—"}</strong></div>
          </div>
        )}
        {approvals.length > 0 && (
          <div class="approval-list">
            <div class="approval-head">
              <span class="eyebrow">Approval needed</span>
              <small>{approvals.length} pending</small>
            </div>
            {approvalError && <p class="approval-error">{approvalError}</p>}
            {approvals.map((approval) => (
              <ApprovalCard key={approval.id} approval={approval}
                busy={approvalBusy === approval.id} onDecide={decideApproval} />
            ))}
          </div>
        )}
        <div class="trace-list">
          {trace.length ? trace.map((event, index) => {
            if (event.type === "run_separator") {
              return (
                <div class="trace-separator" key={`separator-${event.run_id}-${index}`}>
                  <span>Run {String(event.run_id || "").slice(0, 8)}</span>
                </div>
              );
            }
            if (event.type === "tool_start") {
              return (
                <details key={index} class="trace-card">
                  <summary><span class="trace-dot" /><span class="trace-main"><span class="trace-title"><Icon name="tools" size={13} />{event.tool || "tool"}</span><small class="trace-snippet">{JSON.stringify(event.params ?? {}).slice(0, 100)}</small></span><span class="badge">started</span></summary>
                  <div class="trace-body">
                    <span class="trace-label">Input</span>
                    <pre>{JSON.stringify(event.params ?? {}, null, 2)}</pre>
                  </div>
                </details>
              );
            }
            if (event.type === "tool_end") {
              return (
                <details key={index} class="trace-card">
                  <summary><span class={`trace-dot ${event.ok === false ? "error" : "ok"}`} /><span class="trace-main"><span class="trace-title">{event.tool || "tool"}</span><small class="trace-snippet">{String(event.preview || "No output preview.").slice(0, 110)}</small></span><span class={`badge ${event.ok === false ? "bad" : "ok"}`}>{event.ok === false ? "error" : "ok"}{event.ms != null ? ` · ${event.ms}ms` : ""}</span></summary>
                  <div class="trace-body">
                    <span class="trace-label">Output</span>
                    <pre>{event.preview || "No output preview."}</pre>
                  </div>
                </details>
              );
            }
            const label = event.type === "thought" ? "Thinking" : event.type.replaceAll("_", " ");
            const detail = event.tool || event.label || event.text || event.agent || "";
            return (
              <div key={index} class={`trace ${event.type}`}>
                <span class="trace-dot" />
                <div><strong>{label}</strong><small>{detail}</small></div>
              </div>
            );
          }) : <p class="empty">Send a message to see tool calls, inputs, outputs and run status.</p>}
        </div>
      </aside>
    </div>
  );
}
