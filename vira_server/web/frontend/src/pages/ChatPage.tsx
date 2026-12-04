import { useEffect, useRef, useState } from "preact/hooks";
import { api, ApiError, streamChat } from "../api";
import { Icon } from "../components/Icon";
import { RunEventCard } from "../components/RunTimeline";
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

function messageTime(value?: string): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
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
  const [workspaces, setWorkspaces] = useState<{ workspace_id: string; name: string }[]>([]);
  const [workspaceId, setWorkspaceId] = useState<string>("");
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
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [branches, setBranches] = useState<{ branch_id: string; created_at: string }[]>([]);
  const [activeBranchId, setActiveBranchId] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editText, setEditText] = useState("");
  const [actionBusy, setActionBusy] = useState(false);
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

  async function loadWorkspaces() {
    try {
      const data = await api<{ workspaces: { workspace_id: string; name: string }[] }>("/api/v1/workspaces");
      const items = data.workspaces || [];
      setWorkspaces(items);
      setWorkspaceId((current) => current || items[0]?.workspace_id || "");
    } catch {
      // Workspace selection is optional for read-only chats.
    }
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
    setEditingId(null);
    try {
      const [data, branchData] = await Promise.all([
        api<{ messages: Message[] }>(`/api/v1/conversations/${encodeURIComponent(id)}/messages?limit=100`),
        api<{ branch_id: string; created_at: string }[]>(`/api/v1/conversations/${encodeURIComponent(id)}/branches`).catch(() => []),
      ]);
      const list = data.messages || [];
      setMessages(list);
      setBranches(Array.isArray(branchData) ? branchData : []);
      setActiveBranchId(list.length ? String(list[list.length - 1].branch_id || "") : "");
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
        setApprovals([]); setBranches([]); setActiveBranchId("");
      }
    } catch { setMessages([]); setBranches([]); setActiveBranchId(""); }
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

  async function copyMessage(message: Message) {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(message.content || "");
      } else {
        const area = document.createElement("textarea");
        area.value = message.content || "";
        area.style.position = "fixed";
        area.style.opacity = "0";
        document.body.appendChild(area);
        area.select();
        document.execCommand("copy");
        area.remove();
      }
      setCopiedId(message.id);
      window.setTimeout(() => setCopiedId(null), 1400);
    } catch {
      setError("Could not copy this message.");
    }
  }

  async function reloadConversation() {
    if (!activeId) return;
    await loadMessages(activeId);
  }

  async function beginEdit(message: Message) {
    setEditingId(message.id);
    setEditText(message.content);
  }

  async function saveEdit(message: Message) {
    const text = editText.trim();
    if (!text || actionBusy) return;
    setActionBusy(true); setError("");
    try {
      await api(`/api/v1/conversations/${encodeURIComponent(activeId || "")}/messages/${encodeURIComponent(message.id)}/edit`, {
        method: "POST",
        body: JSON.stringify({ content: text }),
      });
      setEditingId(null);
      await reloadConversation();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Edit failed");
    } finally {
      setActionBusy(false);
    }
  }

  async function revertTo(message: Message) {
    if (!activeId || actionBusy) return;
    if (!confirm("Revert the conversation to this message? Later messages stay on their branch but are hidden from this branch.")) return;
    setActionBusy(true); setError("");
    try {
      await api(`/api/v1/conversations/${encodeURIComponent(activeId)}/messages/${encodeURIComponent(message.id)}/revert`, { method: "POST" });
      await reloadConversation();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Revert failed");
    } finally {
      setActionBusy(false);
    }
  }

  async function forkFrom(message: Message) {
    if (!activeId || actionBusy) return;
    setActionBusy(true); setError("");
    try {
      const created = await api<Conversation>(`/api/v1/conversations/${encodeURIComponent(activeId)}/fork`, {
        method: "POST",
        body: JSON.stringify({ message_id: message.id }),
      });
      const conversationId = created.conversation_id || created.id;
      await loadConversations();
      await loadMessages(conversationId);
      navigate(`/app/chat/${conversationId}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Fork failed");
    } finally {
      setActionBusy(false);
    }
  }

  async function regenerate(message: Message) {
    if (!activeId || actionBusy) return;
    setActionBusy(true); setError("");
    try {
      await api(`/api/v1/conversations/${encodeURIComponent(activeId)}/messages/${encodeURIComponent(message.id)}/regenerate`, {
        method: "POST",
        body: JSON.stringify({
          agent_id: agentId || "chat",
          workspace_id: workspaceId || null,
          organization_id: activeOrganization || null,
        }),
      });
      await reloadConversation();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Regenerate failed");
    } finally {
      setActionBusy(false);
    }
  }

  async function switchBranch(branchId: string) {
    if (!activeId || !branchId || branchId === activeBranchId) return;
    setActionBusy(true); setError("");
    try {
      await api(`/api/v1/conversations/${encodeURIComponent(activeId)}/branches/${encodeURIComponent(branchId)}/activate`, { method: "POST" });
      await loadMessages(activeId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Branch switch failed");
    } finally {
      setActionBusy(false);
    }
  }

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
        workspace_id: workspaceId || null,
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
      await loadWorkspaces();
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
            {activeId && messages.length > 0 && (
              <button class="btn ghost" disabled={actionBusy} onClick={() => forkFrom(messages[messages.length - 1])}>Fork chat</button>
            )}
            {activeId && <button class="btn ghost danger" onClick={() => removeConversation(activeId)}>Delete chat</button>}
            {branches.length > 1 && (
              <label class="agent-picker"><span>Branch</span>
                <select value={activeBranchId} disabled={actionBusy} onChange={(event) => switchBranch((event.target as HTMLSelectElement).value)}>
                  {branches.map((branch, index) => <option key={branch.branch_id} value={branch.branch_id}>{index === 0 ? "Main" : `Branch ${index + 1}`}</option>)}
                </select>
              </label>
            )}
            {workspaces.length > 0 && (
              <label class="agent-picker"><span>Workspace</span>
                <select value={workspaceId} onChange={(event) => setWorkspaceId((event.target as HTMLSelectElement).value)}>
                  {workspaces.map((item) => <option key={item.workspace_id} value={item.workspace_id}>{item.name}</option>)}
                </select>
              </label>
            )}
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
          {messages.map((message) => message.role === "user" ? (
            <article key={message.id} class="message user">
              <div class="user-message-wrap">
                {editingId === message.id ? (
                  <div class="message-editor">
                    <textarea value={editText} rows={3} autoFocus
                      onInput={(event) => setEditText((event.target as HTMLTextAreaElement).value)} />
                    <div class="message-editor-actions">
                      <button type="button" class="btn ghost" onClick={() => setEditingId(null)}>Cancel</button>
                      <button type="button" class="btn primary" disabled={!editText.trim() || actionBusy} onClick={() => saveEdit(message)}>{actionBusy ? "Saving…" : "Save & branch"}</button>
                    </div>
                  </div>
                ) : (
                  <div class="user-bubble">{message.content}</div>
                )}
                {editingId !== message.id && (
                  <div class="message-actions user-actions">
                    <button type="button" class="message-action" disabled={actionBusy} onClick={() => beginEdit(message)}>Edit</button>
                    <button type="button" class="message-action" disabled={actionBusy} onClick={() => revertTo(message)}>Revert to here</button>
                    <button type="button" class="message-action" disabled={actionBusy} onClick={() => forkFrom(message)}>Fork</button>
                  </div>
                )}
              </div>
            </article>
          ) : (
            <article key={message.id} class="message assistant">
              <span class="assistant-avatar" aria-hidden="true">V</span>
              <div class="assistant-body">
                <div class="assistant-meta"><strong>{author(message.role)}</strong>{messageTime(message.created_at) && <span>{messageTime(message.created_at)}</span>}</div>
                {message.content
                  ? <div class="answer markdown" dangerouslySetInnerHTML={{ __html: renderMarkdown(message.content) }} />
                  : <div class="thinking" aria-label="VIRA is thinking"><span /><span /><span /></div>}
                {message.content && (
                  <div class="message-actions">
                    <button type="button" class="message-action" onClick={() => copyMessage(message)} aria-label="Copy response">
                      <Icon name={copiedId === message.id ? "check" : "copy"} size={13} />
                      {copiedId === message.id ? "Copied" : "Copy"}
                    </button>
                    <button type="button" class="message-action" disabled={actionBusy} onClick={() => regenerate(message)}>Regenerate</button>
                    <button type="button" class="message-action" disabled={actionBusy} onClick={() => revertTo(message)}>Revert to here</button>
                    <button type="button" class="message-action" disabled={actionBusy} onClick={() => forkFrom(message)}>Fork</button>
                  </div>
                )}
              </div>
            </article>
          ))}
          <div ref={bottomRef} />
        </div>
        {error && <div class="inline-error">{error}</div>}
        <form class="composer" onSubmit={send}>
          <div class="composer-shell">
            <textarea value={input} rows={1} placeholder="Message VIRA…"
              onInput={(event) => {
                const target = event.target as HTMLTextAreaElement;
                setInput(target.value);
                target.style.height = "auto";
                target.style.height = `${Math.min(200, target.scrollHeight)}px`;
              }}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); send(); }
              }} />
            {attachment && (
              <div class="composer-attachment">
                <span class="badge">{attachment.name}</span>
                <button type="button" class="icon-btn tiny" onClick={() => setAttachment(null)} aria-label="Remove attachment">×</button>
              </div>
            )}
            <div class="composer-actions">
              <div class="composer-tools">
                <label class="composer-icon" title="Attach a file">
                  <Icon name="plus" size={17} />
                  <input type="file" hidden onChange={(event) => {
                    const files = (event.target as HTMLInputElement).files;
                    setAttachment(files?.[0] || null);
                  }} />
                </label>
              </div>
              <div class="composer-submit">
                <span class="hint">Shift + Enter for new line</span>
                {busy
                  ? <button type="button" class="composer-send-button stop" onClick={stop} aria-label="Stop response"><Icon name="stop" size={15} /></button>
                  : <button type="submit" class="composer-send-button" disabled={!input.trim()} aria-label="Send message"><Icon name="send" size={16} /></button>}
              </div>
            </div>
          </div>
        </form>
      </section>
      <aside class="inspector">
        <div class="inspector-head">
          <div><span class="eyebrow">Run inspector</span><small>Tool calls, inputs and outputs</small></div>
          <span class={`status ${approvals.length ? "warn" : busy ? "warn" : runStatus === "failed" ? "bad" : runStatus ? "ok" : ""}`}><i />{approvals.length ? "Approval needed" : busy ? "Running" : runStatus || "Idle"}</span>
        </div>
        {runId && <div class="kv"><span>Run</span><code>{runId.slice(0, 12)}…</code></div>}
        {metrics?.strategy && (
          <div class="kv"><span>Strategy</span><span class="strategy-pill"><code>{metrics.strategy}</code><span class="badge ok">{metrics.strategy_source || "explicit"}</span></span></div>
        )}
        {metrics?.strategy_reason && <p class="inspector-reason">{metrics.strategy_reason}</p>}
        {metrics && (
          <div class="inspector-kpis">
            <div><span>Steps</span><strong>{metrics.model_calls ?? metrics.steps ?? 0}</strong></div>
            <div><span>Tools</span><strong>{metrics.tool_calls ?? 0}</strong></div>
            <div><span>Tokens</span><strong>{metrics.total_tokens ?? 0}</strong></div>
            <div><span>Retries</span><strong>{metrics.retries ?? 0}</strong></div>
            <div><span>Reviews</span><strong>{metrics.reviews ?? 0}</strong></div>
            <div><span>Duration</span><strong>{metrics.duration_ms != null ? `${Math.round(metrics.duration_ms)}ms` : "—"}</strong></div>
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
            return <RunEventCard key={`${event.type}-${index}`} event={event} />;
          }) : <p class="empty">Send a message to see strategy, plans, tool calls, reviews and run status.</p>}
        </div>
      </aside>
    </div>
  );
}
