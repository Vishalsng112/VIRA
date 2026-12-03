import { useEffect, useState } from "preact/hooks";
import { api } from "../api";
import { Icon } from "../components/Icon";

type Tab = "knowledge" | "documents" | "memories";

export function KnowledgePage() {
  const [tab, setTab] = useState<Tab>("knowledge");
  const [items, setItems] = useState<any[]>([]);
  const [documents, setDocuments] = useState<any[]>([]);
  const [memories, setMemories] = useState<any[]>([]);
  const [query, setQuery] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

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
  async function refresh() {
    setError("");
    try {
      if (tab === "knowledge") await loadKnowledge(query);
      if (tab === "documents") await loadDocuments();
      if (tab === "memories") await loadMemories();
    } catch (err) { setError(err instanceof Error ? err.message : "Load failed"); }
  }
  useEffect(() => { refresh(); }, [tab]);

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

  async function remove(kind: Tab, id: string) {
    if (!confirm("Delete this item?")) return;
    const path = kind === "knowledge" ? `/api/v1/knowledge/items/${id}` : kind === "documents" ? `/api/v1/rag/documents/${id}` : `/api/v1/memories/${id}`;
    await api(path, { method: "DELETE" }).catch((err) => setError(err.message));
    await refresh();
  }

  return (
    <div class="page">
      <div class="tabs">
        {(["knowledge", "documents", "memories"] as Tab[]).map((item) => (
          <button key={item} class={tab === item ? "active" : ""} onClick={() => setTab(item)}>{item}</button>
        ))}
      </div>
      <div class="toolbar">
        <label class="search"><Icon name="search" /><input placeholder={`Search ${tab}…`} value={query}
          onInput={(e) => setQuery((e.target as HTMLInputElement).value)}
          onKeyDown={(e) => { if (e.key === "Enter") refresh(); }} /></label>
        <button class="btn ghost" onClick={refresh}><Icon name="refresh" />Refresh</button>
        <span class="count">{tab === "knowledge" ? items.length : tab === "documents" ? documents.length : memories.length}</span>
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
            {items.map((item) => (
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
