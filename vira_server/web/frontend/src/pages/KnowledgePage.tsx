import { useEffect, useState } from "preact/hooks";
import { api } from "../api";
import { Icon } from "../components/Icon";
import { useActiveOrganization } from "../org";

type Tab = "knowledge" | "documents" | "memories" | "overview";

function listOf(data: any, key: string): any[] {
  if (Array.isArray(data)) return data;
  return data?.[key] || [];
}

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
  const [inventory, setInventory] = useState<any>(null);
  const [evaluations, setEvaluations] = useState<any[]>([]);
  const [selectedItem, setSelectedItem] = useState<any | null>(null);
  const [editContent, setEditContent] = useState("");
  const [revisions, setRevisions] = useState<any[]>([]);
  const [note, setNote] = useState("");
  const [replacementId, setReplacementId] = useState("");
  const [promoteScope, setPromoteScope] = useState("org");
  const [memorySummary, setMemorySummary] = useState("");
  const activeOrganization = useActiveOrganization();

  async function loadKnowledge(q = "") {
    const org = activeOrganization ? `&organization_id=${encodeURIComponent(activeOrganization)}` : "";
    const data = q
      ? await api<{ results: any[] }>(`/api/v1/knowledge/search?q=${encodeURIComponent(q)}&limit=30${org}`)
      : await api<{ items: any[] }>("/api/v1/knowledge/items?limit=100");
    setItems(q ? listOf(data, "results") : listOf(data, "items"));
  }
  async function loadDocuments() {
    const data = await api<{ documents: any[] }>("/api/v1/rag/documents?limit=100");
    setDocuments(listOf(data, "documents"));
  }
  async function loadMemories() {
    const data = await api<{ memories: any[] }>("/api/v1/memories?limit=100");
    setMemories(listOf(data, "memories"));
  }
  async function loadOverview() {
    const [summary, health, inventoryData, evaluationData] = await Promise.all([
      api("/api/v1/knowledge/admin/overview?limit=500"),
      api("/api/v1/knowledge/admin/retrieval-health"),
      api("/api/v1/knowledge/admin/embedding-inventory"),
      api("/api/v1/knowledge/admin/evaluations?limit=5"),
    ]);
    setOverview(summary);
    setRetrieval(health);
    setInventory(inventoryData);
    setEvaluations(evaluationData as any[]);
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
    const values = Object.fromEntries(new FormData(form).entries());
    const content = String(values.content || "").trim();
    if (!content) return;
    try {
      await api("/api/v1/knowledge/items", { method: "POST", body: JSON.stringify({
        content, scope: values.scope || "personal", kind: values.kind || "note",
        organization_id: activeOrganization || null,
      }) });
      form.reset(); setNotice("Knowledge saved."); await loadKnowledge();
    } catch (err) { setError(err instanceof Error ? err.message : "Save failed"); }
  }

  async function selectItem(item: any) {
    setSelectedItem(item); setEditContent(item.content || ""); setRevisions([]); setNote("");
    try {
      const data = await api<{ revisions: any[] }>(`/api/v1/knowledge/items/${encodeURIComponent(item.id)}/revisions`);
      setRevisions(data.revisions || []);
    } catch { setRevisions([]); }
  }
  async function correctItem() {
    if (!selectedItem) return;
    try {
      await api(`/api/v1/knowledge/items/${encodeURIComponent(selectedItem.id)}/correct`, {
        method: "POST", body: JSON.stringify({ content: editContent, note }),
      });
      setNotice("Knowledge corrected."); await loadKnowledge(); await selectItem({ ...selectedItem, content: editContent });
    } catch (err) { setError(err instanceof Error ? err.message : "Correction failed"); }
  }
  async function rollback(version: number) {
    if (!selectedItem) return;
    try {
      await api(`/api/v1/knowledge/items/${encodeURIComponent(selectedItem.id)}/rollback/${version}`, { method: "POST" });
      setNotice(`Rolled back to revision ${version}.`); await loadKnowledge(); await selectItem(selectedItem);
    } catch (err) { setError(err instanceof Error ? err.message : "Rollback failed"); }
  }
  async function feedback(useful: boolean) {
    if (!selectedItem) return;
    try {
      await api(`/api/v1/knowledge/items/${encodeURIComponent(selectedItem.id)}/feedback`, {
        method: "POST", body: JSON.stringify({ useful, muted: false, note }),
      });
      setNotice("Feedback recorded.");
    } catch (err) { setError(err instanceof Error ? err.message : "Feedback failed"); }
  }
  async function promote() {
    if (!selectedItem) return;
    try {
      await api(`/api/v1/knowledge/items/${encodeURIComponent(selectedItem.id)}/promote`, {
        method: "POST", body: JSON.stringify({ target_scope: promoteScope }),
      });
      setNotice(`Promoted to ${promoteScope}.`); await loadKnowledge();
    } catch (err) { setError(err instanceof Error ? err.message : "Promotion failed"); }
  }
  async function supersede() {
    if (!selectedItem || !replacementId) return;
    try {
      await api(`/api/v1/knowledge/items/${encodeURIComponent(selectedItem.id)}/supersede?replacement_id=${encodeURIComponent(replacementId)}`, { method: "POST" });
      setNotice("Item superseded."); await loadKnowledge();
    } catch (err) { setError(err instanceof Error ? err.message : "Supersede failed"); }
  }
  async function uploadDocument(event: Event) {
    event.preventDefault();
    const form = event.currentTarget as HTMLFormElement;
    const fileInput = form.querySelector('input[type="file"]') as HTMLInputElement;
    const file = fileInput?.files?.[0];
    if (!file) { setError("Choose a file to upload."); return; }
    const buffer = await file.arrayBuffer();
    const bytes = new Uint8Array(buffer);
    let binary = "";
    bytes.forEach((byte) => { binary += String.fromCharCode(byte); });
    const content_base64 = btoa(binary);
    try {
      await api("/api/v1/rag/documents/file", {
        method: "POST",
        body: JSON.stringify({ filename: file.name, title: file.name, content_base64 }),
      });
      form.reset(); setNotice("File indexed."); await loadDocuments();
    } catch (err) { setError(err instanceof Error ? err.message : "Upload failed"); }
  }
  async function compactMemories() {
    try {
      const result = await api<any>("/api/v1/memories/compact?keep=50", { method: "POST" });
      setNotice(`Compacted ${result.compacted ?? 0} memories.`); await loadMemories();
    } catch (err) { setError(err instanceof Error ? err.message : "Compaction failed"); }
  }
  async function loadMemorySummary() {
    try {
      const data = await api<any>("/api/v1/memories/summary");
      setMemorySummary(data.summary || "");
    } catch (err) { setError(err instanceof Error ? err.message : "Summary failed"); }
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
        <button class="btn ghost" onClick={refresh} aria-label="Refresh"><Icon name="refresh" />Refresh</button>
        <span class="count">{tab === "knowledge" ? items.length : tab === "documents" ? documents.length : tab === "memories" ? memories.length : overview ? overview.knowledge.total : 0}</span>
      </div>
      {error && <p class="error-text">{error}</p>}
      {notice && <p class="notice success">{notice}</p>}

      {tab === "knowledge" && (
        <>
          <details class="panel disclosure"><summary><Icon name="plus" />Add knowledge</summary>
            <form class="form" onSubmit={addKnowledge}>
              <div class="form-row">
                <label class="field"><span>Scope</span><select name="scope"><option value="personal">personal</option><option value="org">organization</option><option value="global">global</option></select></label>
                <label class="field"><span>Kind</span><select name="kind"><option value="note">note</option><option value="fact">fact</option><option value="decision">decision</option><option value="preference">preference</option><option value="procedure">procedure</option><option value="lesson">lesson</option></select></label>
              </div>
              <label class="field"><span>Content</span><textarea name="content" rows={3} required placeholder="A fact, preference or procedure VIRA should remember." /></label>
              <button class="btn primary">Save knowledge</button>
            </form>
          </details>
          <div class="stack">
            {items.map((item: any) => (
              <article class={`item-card ${selectedItem?.id === item.id ? "active" : ""}`} key={item.id} onClick={() => selectItem(item)}>
                <div class="item-head"><span class="badge">{item.scope || item._origin || "knowledge"}</span><span class="badge">{item.status || "verified"}</span>
                  <button class="icon-btn tiny" onClick={(e) => { e.stopPropagation(); remove("knowledge", item.id); }}><Icon name="trash" size={14} /></button></div>
                <p>{item.content}</p>
                <small>{item.kind || "fact"} · {item.updated_at ? new Date(item.updated_at).toLocaleString() : "—"}</small>
              </article>
            ))}
            {!items.length && <p class="empty">No knowledge items yet.</p>}
          </div>
          {selectedItem && (
            <section class="panel">
              <header class="panel-head"><div><span class="eyebrow">{selectedItem.scope} · {selectedItem.kind}</span><h2>Advanced editing</h2></div>
                <span class={`badge ${selectedItem.status === "deprecated" ? "bad" : "ok"}`}>{selectedItem.status}</span></header>
              <label class="field"><span>Content</span>
                <textarea class="editor compact" value={editContent} onInput={(e) => setEditContent((e.target as HTMLTextAreaElement).value)} /></label>
              <label class="field"><span>Note</span><input value={note} onInput={(e) => setNote((e.target as HTMLInputElement).value)} /></label>
              <div class="toolbar wrap">
                <button class="btn primary" onClick={correctItem}>Save correction</button>
                <button class="btn ghost" onClick={() => feedback(true)}>Mark useful</button>
                <button class="btn ghost" onClick={() => feedback(false)}>Mark not useful</button>
                <select value={promoteScope} onChange={(e) => setPromoteScope((e.target as HTMLSelectElement).value)}>
                  <option value="org">org</option><option value="global">global</option><option value="agent">agent</option>
                </select>
                <button class="btn ghost" onClick={promote}>Promote</button>
              </div>
              <div class="section-head"><h3>Supersede</h3></div>
              <div class="inline-form">
                <select value={replacementId} onChange={(e) => setReplacementId((e.target as HTMLSelectElement).value)}>
                  <option value="">Select replacement…</option>
                  {items.filter((item) => item.id !== selectedItem.id).map((item) => (
                    <option key={item.id} value={item.id}>{item.content.slice(0, 70)}</option>
                  ))}
                </select>
                <button class="btn ghost danger" onClick={supersede} disabled={!replacementId}>Supersede</button>
              </div>
              <div class="section-head"><h3>Revisions</h3><span>{revisions.length}</span></div>
              <div class="stack">{revisions.map((revision) => (
                <article class="item-card" key={revision.revision_id || revision.version}>
                  <div class="item-head"><strong>Revision {revision.version}</strong><small>{revision.created_at ? new Date(revision.created_at).toLocaleString() : ""}</small>
                    <button class="btn ghost" onClick={() => rollback(revision.version)}>Rollback</button></div>
                  <p>{revision.content}</p>
                </article>
              ))}</div>
            </section>
          )}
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
              <button class="btn ghost" onClick={reindexEmbeddings} aria-label="Refresh"><Icon name="refresh" />Reindex embeddings</button></article>
          </div>
          <div class="card-grid">
            <section class="panel"><span class="eyebrow">Embedding inventory</span>
              {inventory ? (
                <>
                  <h2>{inventory.total || 0}</h2>
                  <small>{inventory.active?.provider} · {inventory.active?.model} · {inventory.active?.dimensions || "?"} dims</small>
                  <small>{inventory.stale_vectors ? `${inventory.stale_vectors} stale vectors` : "all vectors match the active model"}</small>
                  <small>ANN {inventory.ann?.backend || "exact"} {inventory.ann?.enabled ? `· ${inventory.ann.count} indexed` : ""} · reranker {inventory.reranker?.enabled ? inventory.reranker.model : "off"}</small>
                  <small>orphans: {Object.entries(inventory.orphans || {}).map(([key, value]) => `${key} ${value}`).join(" · ") || "none"}</small>
                  <div class="stack">{(inventory.groups || []).map((group: any) => (
                    <article class="item-card" key={`${group.provider}-${group.model}-${group.dimensions}`}>
                      <div class="item-head"><span class="badge">{group.provider}</span><span class="badge">{group.dimensions} dims</span></div>
                      <p>{group.model}</p><small>{group.vectors} vectors</small>
                    </article>
                  ))}</div>
                  <small>jobs: {(inventory.jobs || []).slice(0, 3).map((job: any) => `${job.type} ${job.status}`).join(" · ") || "none"}</small>
                </>
              ) : <p class="empty">Inventory unavailable.</p>}
            </section>
            <section class="panel"><span class="eyebrow">Retrieval evaluation</span>
              {evaluations.length ? (
                <>
                  <h2>{Math.round((evaluations[0].metrics?.recall_at_k || 0) * 100)}% recall</h2>
                  <small>{evaluations[0].model} · {evaluations[0].dimensions} dims · k={evaluations[0].k}</small>
                  <small>MRR {evaluations[0].metrics?.mrr ?? "—"} · FPR {evaluations[0].metrics?.false_positive_rate ?? "—"} · p95 {evaluations[0].metrics?.latency_p95_ms ?? "—"} ms</small>
                  <small>{evaluations[0].cases} queries · {new Date(evaluations[0].created_at).toLocaleString()}</small>
                </>
              ) : <p class="empty">No evaluation runs yet. POST golden cases to /api/v1/knowledge/admin/evaluate.</p>}
            </section>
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
            <form class="form" onSubmit={uploadDocument}>
              <label class="field"><span>Upload a text, PDF or document file</span><input type="file" /></label>
              <button class="btn ghost" type="submit">Upload and index file</button>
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
          <div class="toolbar wrap">
            <button class="btn ghost" onClick={compactMemories}>Compact memories</button>
            <button class="btn ghost" onClick={loadMemorySummary}>Summarize memories</button>
          </div>
          {memorySummary && <section class="panel"><span class="eyebrow">Memory summary</span><p>{memorySummary}</p></section>}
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
