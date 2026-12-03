import { useEffect, useState } from "preact/hooks";
import { api } from "../api";
import { Icon } from "../components/Icon";

type Tab = "knowledge" | "documents" | "memories" | "overview";

export function KnowledgePage() {
  const [tab, setTab] = useState<Tab>("knowledge");
  const [items, setItems] = useState<any[]>([]);
  const [documents, setDocuments] = useState<any[]>([]);
  const [memories, setMemories] = useState<any[]>([]);
  const [query, setQuery] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [overview, setOverview] = useState<any>(null);
  const [isAdmin, setIsAdmin] = useState(false);
  const [liveEvents, setLiveEvents] = useState<any[]>([]);
  const [live, setLive] = useState(false);
  const [retrieval, setRetrieval] = useState<any>(null);

  async function loadKnowledge(q = "") {
    const data = q
      ? await api<{ results: any[] }>(`/api/v1/knowledge/search?q=${encodeURIComponent(q)}&limit=30`)
      : await api<{ items: any[] }>("/api/v1/knowledge/items?limit=100");
    setItems(q ? (data as any).results || [] : (data as any).items || []);
  }
  async function loadDocuments() {
    const data = await api<{ documents: any[] }>("/api/v1/rag/documents?limit=100");
    setDocuments(data.documents || []);
  }
  async function loadMemories() {
    const data = await api<{ memories: any[] }>("/api/v1/memories?limit=100");
    setMemories(data.memories || []);
  }
  async function loadOverview() {
    const [summary, health] = await Promise.all([
      api("/api/v1/knowledge/admin/overview?limit=500"),
      api("/api/v1/knowledge/admin/retrieval-health"),
    ]);
    setOverview(summary);
    setRetrieval(health);
  }
  async function refresh() {
    setError("");
    try {
      if (tab === "knowledge") await loadKnowledge(query);
      if (tab === "documents") await loadDocuments();
      if (tab === "memories") await loadMemories();
      if (tab === "overview") await loadOverview();
    } catch (err) { setError(err instanceof Error ? err.message : "Load failed"); }
  }
  useEffect(() => { refresh(); }, [tab]);
  useEffect(() => {
    api<{ roles: string[] }>("/api/v1/auth/me")
      .then((user) => setIsAdmin(user.roles.includes("admin")))
      .catch(() => setIsAdmin(false));
  }, []);

  useEffect(() => {
    if (tab !== "overview" || !isAdmin) {
      setLive(false);
      return;
    }
    const source = new EventSource("/api/v1/events/stream");
    source.onopen = () => setLive(true);
    source.onerror = () => setLive(false);
    source.onmessage = (message) => {
      try {
        const event = JSON.parse(message.data);
        if (!String(event.type || "").startsWith("knowledge.")) return;
        setLiveEvents((current) => [event, ...current].slice(0, 12));
        loadOverview().catch(() => undefined);
      } catch { /* ignore malformed stream frames */ }
    };
    const timer = window.setInterval(() => {
      loadOverview().catch(() => undefined);
    }, 15000);
    return () => {
      source.close();
      window.clearInterval(timer);
      setLive(false);
    };
  }, [tab, isAdmin]);

  async function addKnowledge(event: Event) {
    event.preventDefault();
    const form = event.currentTarget as HTMLFormElement;
    const content = (new FormData(form).get("content") as string || "").trim();
    if (!content) return;
    try {
      await api("/api/v1/knowledge/items", { method: "POST", body: JSON.stringify({ content, requested_by_user: true }) });
      form.reset(); setNotice("Knowledge saved."); await loadKnowledge();
    } catch (err) { setError(err instanceof Error ? err.message : "Save failed"); }
  }

  async function addDocument(event: Event) {
    event.preventDefault();
    const form = event.currentTarget as HTMLFormElement;
    const values = Object.fromEntries(new FormData(form).entries());
    try {
      await api("/api/v1/rag/documents", { method: "POST", body: JSON.stringify(values) });
      form.reset(); setNotice("Document indexed."); await loadDocuments();
    } catch (err) { setError(err instanceof Error ? err.message : "Index failed"); }
  }

  async function reindexEmbeddings() {
    if (!confirm("Queue an embedding reindex for all memories and knowledge?")) return;
    try {
      await api("/api/v1/knowledge/admin/reindex-embeddings", {
        method: "POST",
        body: JSON.stringify({ scope: "all" }),
      });
      setNotice("Embedding reindex queued.");
      await loadOverview();
    } catch (err) { setError(err instanceof Error ? err.message : "Reindex failed"); }
  }

  async function remove(kind: Tab, id: string) {
    if (!confirm("Delete this item?")) return;
    const path = kind === "knowledge" ? `/api/v1/knowledge/items/${id}` : kind === "documents" ? `/api/v1/rag/documents/${id}` : `/api/v1/memories/${id}`;
    await api(path, { method: "DELETE" }).catch((err) => setError(err.message));
    await refresh();
  }

  return (
    <div class="page">
      <div class="tabs">
        {(["knowledge", "documents", "memories", ...(isAdmin ? ["overview"] : [])] as Tab[]).map((item: any) => (
          <button key={item} class={tab === item ? "active" : ""} onClick={() => setTab(item)}>{item}</button>
        ))}
      </div>
      <div class="toolbar">
        <label class="search"><Icon name="search" /><input placeholder={`Search ${tab}…`} value={query}
          onInput={(e) => setQuery((e.target as HTMLInputElement).value)}
          onKeyDown={(e) => { if (e.key === "Enter") refresh(); }} /></label>
        <button class="btn ghost" onClick={refresh}><Icon name="refresh" />Refresh</button>
        <span class="count">{tab === "knowledge" ? items.length : tab === "documents" ? documents.length : tab === "memories" ? memories.length : overview ? overview.knowledge.total : 0}</span>
      </div>
      {error && <p class="error-text">{error}</p>}
      {notice && <p class="notice success">{notice}</p>}

      {tab === "knowledge" && (
        <>
          <details class="panel disclosure"><summary><Icon name="plus" />Add knowledge</summary>
            <form class="form" onSubmit={addKnowledge}>
              <label class="field"><span>Content</span><textarea name="content" rows={3} required placeholder="A fact, preference or procedure VIRA should remember." /></label>
              <button class="btn primary">Save knowledge</button>
            </form>
          </details>
          <div class="stack">
            {items.map((item: any) => (
              <article class="item-card" key={item.id}>
                <div class="item-head"><span class="badge">{item.scope || item._origin || "knowledge"}</span><span class="badge">{item.status || "verified"}</span>
                  <button class="icon-btn tiny" onClick={() => remove("knowledge", item.id)}><Icon name="trash" size={14} /></button></div>
                <p>{item.content}</p>
                <small>{item.kind || item.kind === "document" ? item.kind : "fact"} · {new Date(item.updated_at || item.created_at || Date.now()).toLocaleString()}</small>
              </article>
            ))}
            {!items.length && <p class="empty">No knowledge items yet.</p>}
          </div>
        </>
      )}

      {tab === "overview" && overview && (
        <>
          <div class="toolbar">
            <span class={`badge ${live ? "ok" : "warn"}`}>{live ? "live events" : "polling"}</span>
            <span class="badge">{liveEvents.length} recent events</span>
          </div>
          <div class="card-grid">
            <article class="panel"><span class="eyebrow">Knowledge</span><h2>{overview.knowledge.total}</h2>
              <small>{Object.entries(overview.knowledge.by_scope).map(([k, v]) => `${k} ${v}`).join(" · ") || "No items"}</small></article>
            <article class="panel"><span class="eyebrow">Memory</span><h2>{overview.memory.total}</h2>
              <small>{Object.entries(overview.memory.by_type).map(([k, v]) => `${k} ${v}`).join(" · ") || "No memories"}</small></article>
            <article class="panel"><span class="eyebrow">Agent messages</span><h2>{overview.mailbox.messages}</h2>
              <small>{Object.entries(overview.mailbox.by_status).map(([k, v]) => `${k} ${v}`).join(" · ") || "No messages"}</small></article>
            <article class="panel"><span class="eyebrow">Expired memory</span><h2>{overview.memory.expired}</h2>
              <small>pending retention purge</small></article>
            <article class="panel"><span class="eyebrow">Retrieval</span>
              <h2>{retrieval ? (retrieval.ok ? "healthy" : "degraded") : "checking"}</h2>
              <small>{retrieval ? `${retrieval.provider} · ${retrieval.model} · ${retrieval.dimensions || "?"} dims · ${retrieval.latency_ms} ms${retrieval.fallback ? " · fallback active" : ""}` : "measuring embeddings"}</small>
              <button class="btn ghost" onClick={reindexEmbeddings}><Icon name="refresh" />Reindex embeddings</button></article>
          </div>
          <div class="card-grid">
            <section class="panel"><span class="eyebrow">Most used knowledge</span>
              <div class="stack">{(overview.knowledge.top_used || []).map((item: any) => (
                <article class="item-card" key={item.id}><div class="item-head"><span class="badge">{item.scope}</span><span class="badge">{item.use_count} uses</span></div><p>{item.content}</p></article>
              ))}{!(overview.knowledge.top_used || []).length && <p class="empty">No usage recorded yet.</p>}</div></section>
            <section class="panel"><span class="eyebrow">Contradictions</span>
              <div class="stack">{(overview.knowledge.contradictions || []).map((item: any) => (
                <article class="item-card" key={item.id}><div class="item-head"><span class="badge">{item.scope}</span><span class="badge">deprecated</span></div><p>{item.content}</p><small>{item.reason || "resolved by newer evidence"}</small></article>
              ))}{!(overview.knowledge.contradictions || []).length && <p class="empty">No unresolved contradictions.</p>}</div></section>
          </div>
          <section class="panel"><span class="eyebrow">Live knowledge events</span>
            <div class="stack">{liveEvents.map((event: any) => (
              <article class="item-card" key={event.id || `${event.type}-${event.timestamp}`}><div class="item-head"><span class="badge">{event.type}</span><small>{new Date(event.timestamp || Date.now()).toLocaleTimeString()}</small></div><small>{event.data?.item_id || event.data?.winner_id || "knowledge"}</small></article>
            ))}{!liveEvents.length && <p class="empty">Waiting for knowledge events…</p>}</div></section>
          <section class="panel"><span class="eyebrow">Recent knowledge events</span>
            <div class="stack">{(overview.recent_knowledge_events || []).map((event: any) => (
              <article class="item-card" key={event.id}><div class="item-head"><span class="badge">{event.event}</span><small>{new Date(event.created_at).toLocaleString()}</small></div><small>{event.item_id || "global"}</small></article>
            ))}{!(overview.recent_knowledge_events || []).length && <p class="empty">No events yet.</p>}</div></section>
        </>
      )}

      {tab === "documents" && (
        <>
          <details class="panel disclosure"><summary><Icon name="plus" />Index a document</summary>
            <form class="form" onSubmit={addDocument}>
              <div class="form-row"><label class="field grow"><span>Title</span><input name="title" required /></label>
                <label class="field grow"><span>Source</span><input name="source" value="manual" /></label></div>
              <label class="field"><span>Content</span><textarea name="content" rows={5} required /></label>
              <button class="btn primary">Index document</button>
            </form>
          </details>
          <div class="stack">
            {documents.map((doc) => (
              <article class="item-card" key={doc.id}>
                <div class="item-head"><strong>{doc.title}</strong><span class="badge">{doc.chunks ?? 0} chunks</span>
                  <button class="icon-btn tiny" onClick={() => remove("documents", doc.id)}><Icon name="trash" size={14} /></button></div>
                <small>{doc.source} · {new Date(doc.created_at).toLocaleString()}</small>
              </article>
            ))}
            {!documents.length && <p class="empty">No documents indexed.</p>}
          </div>
        </>
      )}

      {tab === "memories" && (
        <div class="stack">
          {memories.map((memory) => (
            <article class="item-card" key={memory.id}>
              <div class="item-head"><span class="badge">{memory.memory_type || "memory"}</span><span class="badge">importance {Number(memory.importance || 0).toFixed(2)}</span>
                <button class="icon-btn tiny" onClick={() => remove("memories", memory.id)}><Icon name="trash" size={14} /></button></div>
              <p>{memory.content}</p>
              <small>{new Date(memory.created_at).toLocaleString()}</small>
            </article>
          ))}
          {!memories.length && <p class="empty">No memories stored.</p>}
        </div>
      )}
    </div>
  );
}
