import { useEffect, useState } from "preact/hooks";
import { api } from "../api";
import { Icon } from "../components/Icon";
import { useActiveOrganization } from "../org";

type Tab = "files" | "storage";

export function WorkspacePage() {
  const [tab, setTab] = useState<Tab>("files");
  const activeOrganization = useActiveOrganization();
  const [workspaces, setWorkspaces] = useState<any[]>([]);
  const [selected, setSelected] = useState<any | null>(null);
  const [files, setFiles] = useState<any[]>([]);
  const [grants, setGrants] = useState<any[]>([]);
  const [path, setPath] = useState("README.md");
  const [content, setContent] = useState("");
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<any[]>([]);
  const [name, setName] = useState("");
  const [grantUserId, setGrantUserId] = useState("");
  const [grantRole, setGrantRole] = useState("read");
  const [objects, setObjects] = useState<any[]>([]);
  const [storageHealth, setStorageHealth] = useState<any>(null);
  const [workspaceUsage, setWorkspaceUsage] = useState<any>(null);
  const [storageUsage, setStorageUsage] = useState<any>(null);
  const [objectMetadata, setObjectMetadata] = useState<any>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  async function loadWorkspaces() {
    try {
      const data = await api<{ workspaces: any[] }>("/api/v1/workspaces");
      setWorkspaces(data.workspaces || []);
      if (!selected && data.workspaces?.length) await selectWorkspace(data.workspaces[0]);
    } catch (err) { setError(err instanceof Error ? err.message : "Load failed"); }
  }
  async function selectWorkspace(workspace: any) {
    setSelected(workspace); setFiles([]); setResults([]); setGrants([]); setError("");
    try {
      const [fileData, grantData, usageData] = await Promise.all([
        api<any[]>(`/api/v1/workspaces/${encodeURIComponent(workspace.workspace_id)}/files`),
        api<any[]>(`/api/v1/workspaces/${encodeURIComponent(workspace.workspace_id)}/grants`),
        api<any>(`/api/v1/workspaces/${encodeURIComponent(workspace.workspace_id)}/usage`).catch(() => null),
      ]);
      setFiles(fileData || []);
      setGrants(grantData || []);
      setWorkspaceUsage(usageData);
    } catch (err) { setError(err instanceof Error ? err.message : "Could not load workspace"); }
  }
  async function createWorkspace(event: Event) {
    event.preventDefault();
    if (!name.trim()) return;
    try {
      const workspace = await api<any>("/api/v1/workspaces", {
        method: "POST", body: JSON.stringify({
          name: name.trim(),
          organization_id: activeOrganization || null,
        }),
      });
      setName(""); setMessage("Workspace created."); await loadWorkspaces(); await selectWorkspace(workspace);
    } catch (err) { setError(err instanceof Error ? err.message : "Create failed"); }
  }
  async function openFile(file: any) {
    if (file.kind === "dir") return;
    setPath(file.path); setError("");
    try {
      const data = await api<any>(`/api/v1/workspaces/${encodeURIComponent(selected.workspace_id)}/file?path=${encodeURIComponent(file.path)}`);
      setContent(data.content || "");
    } catch (err) { setError(err instanceof Error ? err.message : "Read failed"); }
  }
  async function saveFile(event: Event) {
    event.preventDefault();
    if (!selected) return;
    try {
      await api(`/api/v1/workspaces/${encodeURIComponent(selected.workspace_id)}/file`, {
        method: "PUT", body: JSON.stringify({ path, content }),
      });
      setMessage(`Saved ${path}`); await selectWorkspace(selected);
    } catch (err) { setError(err instanceof Error ? err.message : "Save failed"); }
  }
  async function deleteFile(file: any) {
    if (!selected || !confirm(`Delete ${file.path}?`)) return;
    try {
      await api(`/api/v1/workspaces/${encodeURIComponent(selected.workspace_id)}/file?path=${encodeURIComponent(file.path)}`, { method: "DELETE" });
      setMessage(`Deleted ${file.path}`); await selectWorkspace(selected);
    } catch (err) { setError(err instanceof Error ? err.message : "Delete failed"); }
  }
  async function search(event: Event) {
    event.preventDefault();
    if (!selected || !query.trim()) return;
    try {
      const data = await api<any[]>(`/api/v1/workspaces/${encodeURIComponent(selected.workspace_id)}/search?query=${encodeURIComponent(query)}`);
      setResults(data || []);
    } catch (err) { setError(err instanceof Error ? err.message : "Search failed"); }
  }
  async function addGrant(event: Event) {
    event.preventDefault();
    if (!selected || !grantUserId) return;
    try {
      await api(`/api/v1/workspaces/${encodeURIComponent(selected.workspace_id)}/grants`, {
        method: "POST", body: JSON.stringify({ user_id: Number(grantUserId), role: grantRole }),
      });
      setGrantUserId(""); setMessage("Workspace grant added."); await selectWorkspace(selected);
    } catch (err) { setError(err instanceof Error ? err.message : "Grant failed"); }
  }
  async function revokeGrant(grant: any) {
    if (!selected || !confirm(`Revoke ${grant.role} access for user ${grant.user_id}?`)) return;
    try {
      await api(`/api/v1/workspaces/${encodeURIComponent(selected.workspace_id)}/grants/${encodeURIComponent(grant.grant_id)}`, { method: "DELETE" });
      setMessage("Grant revoked."); await selectWorkspace(selected);
    } catch (err) { setError(err instanceof Error ? err.message : "Revoke failed"); }
  }
  async function loadStorage() {
    try {
      const [items, health, usage] = await Promise.allSettled([
        api<{ objects: any[] }>("/api/v1/storage/objects?limit=100"),
        api<any>("/api/v1/storage/health"),
        api<any>("/api/v1/storage/usage"),
      ]);
      setObjects(items.status === "fulfilled" ? items.value.objects || [] : []);
      setStorageHealth(health.status === "fulfilled" ? health.value : null);
      setStorageUsage(usage.status === "fulfilled" ? usage.value : null);
    } catch (err) { setError(err instanceof Error ? err.message : "Storage load failed"); }
  }
  async function uploadObject(event: Event) {
    event.preventDefault();
    const form = event.currentTarget as HTMLFormElement;
    const fileInput = form.querySelector('input[type="file"]') as HTMLInputElement;
    const file = fileInput?.files?.[0];
    if (!file) { setError("Choose a file to upload."); return; }
    const bytes = new Uint8Array(await file.arrayBuffer());
    let binary = "";
    bytes.forEach((byte) => { binary += String.fromCharCode(byte); });
    try {
      await api("/api/v1/storage/objects/upload", {
        method: "POST",
        body: JSON.stringify({
          key: file.name,
          content_base64: btoa(binary),
          content_type: file.type || "application/octet-stream",
        }),
      });
      form.reset(); setMessage("Object uploaded."); await loadStorage();
    } catch (err) { setError(err instanceof Error ? err.message : "Upload failed"); }
  }
  async function inspectObject(item: any) {
    try {
      setObjectMetadata(await api<any>(`/api/v1/storage/objects/${encodeURIComponent(item.object_id)}/metadata`));
    } catch (err) { setError(err instanceof Error ? err.message : "Metadata failed"); }
  }
  async function downloadObject(item: any) {
    const response = await fetch(`/api/v1/storage/objects/${encodeURIComponent(item.object_id)}/download`, { credentials: "include" });
    if (!response.ok) { setError("Download failed"); return; }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url; link.download = item.key || "object"; link.click(); URL.revokeObjectURL(url);
  }
  async function deleteObject(item: any) {
    if (!confirm(`Delete ${item.key}?`)) return;
    try {
      await api(`/api/v1/storage/objects/${encodeURIComponent(item.object_id)}`, { method: "DELETE" });
      setObjectMetadata(null); setMessage("Object deleted."); await loadStorage();
    } catch (err) { setError(err instanceof Error ? err.message : "Delete failed"); }
  }
  useEffect(() => { loadWorkspaces(); }, []);
  useEffect(() => { if (tab === "storage") loadStorage(); }, [tab]);

  return (
    <div class="page workspace-page">
      <div class="tabs">
        <button class={tab === "files" ? "active" : ""} onClick={() => setTab("files")}>Workspaces</button>
        <button class={tab === "storage" ? "active" : ""} onClick={() => setTab("storage")}>Storage</button>
      </div>
      {error && <p class="error-text">{error}</p>}
      {message && <p class="notice success">{message}</p>}

      {tab === "files" && (
        <div class="two-col">
          <section class="panel">
            <header class="panel-head"><div><span class="eyebrow">Workspaces</span><h2>Files</h2></div>
              <button class="icon-btn" onClick={loadWorkspaces} aria-label="Refresh"><Icon name="refresh" /></button></header>
            <form class="inline-form" onSubmit={createWorkspace}>
              <input placeholder="New workspace name" value={name} onInput={(event) => setName((event.target as HTMLInputElement).value)} />
              <button class="btn primary" type="submit" aria-label="Add"><Icon name="plus" />Create</button>
            </form>
            <div class="stack">{workspaces.map((workspace) => (
              <button class={`list-card ${selected?.workspace_id === workspace.workspace_id ? "active" : ""}`}
                key={workspace.workspace_id} onClick={() => selectWorkspace(workspace)}>
                <Icon name="knowledge" /><span class="grow"><strong>{workspace.name}</strong><small>{workspace.root}</small></span>
              </button>
            ))}{!workspaces.length && <p class="empty">No workspaces yet.</p>}</div>
            {selected && (
              <>
                {workspaceUsage && (
                  <div class="usage-block">
                    <div class="kv"><span>Usage</span><strong>{Math.round(workspaceUsage.bytes / 1024)} KB / {Math.round(workspaceUsage.quota / 1024 / 1024)} MB</strong></div>
                    <div class="quota-bar"><span style={{ width: `${Math.min(100, workspaceUsage.percent)}%` }} /></div>
                    <small>{workspaceUsage.files} files · {workspaceUsage.percent}%</small>
                  </div>
                )}
                <div class="section-head"><h3>Files</h3><span>{files.length}</span></div>
                <div class="stack">{files.map((file) => (
                  <div class="list-card" key={file.path}>
                    <button class="icon-btn tiny" onClick={() => openFile(file)}><Icon name={file.kind === "dir" ? "knowledge" : "tools"} /></button>
                    <button class="grow" onClick={() => openFile(file)}><strong>{file.path}</strong><small>{file.kind} · {file.size} bytes</small></button>
                    <button class="icon-btn tiny" onClick={() => deleteFile(file)}><Icon name="trash" size={14} /></button>
                  </div>
                ))}{!files.length && <p class="empty">Workspace is empty.</p>}</div>
              </>
            )}
          </section>

          <section class="panel">
            <header class="panel-head"><div><span class="eyebrow">{selected?.name || "Workspace"}</span><h2>{path}</h2></div></header>
            <form class="stack" onSubmit={saveFile}>
              <label class="field"><span>Path</span><input value={path} onInput={(e) => setPath((e.target as HTMLInputElement).value)} /></label>
              <label class="field"><span>Content</span><textarea class="editor" value={content} onInput={(e) => setContent((e.target as HTMLTextAreaElement).value)} /></label>
              <div class="toolbar"><button class="btn primary" type="submit"><Icon name="send" />Save file</button></div>
            </form>
            <div class="section-head"><h3>Access grants</h3><span>{grants.length}</span></div>
            <form class="inline-form" onSubmit={addGrant}>
              <input placeholder="User ID" value={grantUserId} onInput={(e) => setGrantUserId((e.target as HTMLInputElement).value)} />
              <select value={grantRole} onChange={(e) => setGrantRole((e.target as HTMLSelectElement).value)}>
                <option value="read">read</option><option value="write">write</option>
              </select>
              <button class="btn ghost" type="submit">Add grant</button>
            </form>
            <div class="stack">{grants.map((grant) => (
              <div class="kv" key={grant.grant_id}><span>User {grant.user_id}</span><span class="badge">{grant.role}</span>
                <button class="icon-btn tiny" onClick={() => revokeGrant(grant)}><Icon name="trash" size={14} /></button></div>
            ))}</div>
            <div class="section-head"><h3>Search</h3></div>
            <form class="inline-form" onSubmit={search}>
              <input placeholder="Search file names and contents" value={query} onInput={(e) => setQuery((e.target as HTMLInputElement).value)} />
              <button class="btn ghost" type="submit"><Icon name="search" />Search</button>
            </form>
            <div class="stack">{results.map((result, index) => (
              <article class="item-card" key={index}>
                <div class="item-head"><strong>{result.path}</strong><span class="badge">line {result.line || 1}</span></div>
                <p>{result.text || result.kind}</p>
              </article>
            ))}</div>
          </section>
        </div>
      )}

      {tab === "storage" && (
        <div class="two-col">
          <section class="panel">
            <header class="panel-head"><div><span class="eyebrow">Objects</span><h2>Storage browser</h2></div>
              <button class="icon-btn" onClick={loadStorage} aria-label="Refresh"><Icon name="refresh" /></button></header>
            {storageHealth && <div class="kv-grid">
              <div><span>Backend</span><strong>{storageHealth.backend}</strong></div>
              <div><span>Status</span><strong>{storageHealth.status}</strong></div>
              <div><span>Objects</span><strong>{objects.length}</strong></div>
            </div>}
            {storageUsage && (
              <div class="usage-block">
                <div class="kv"><span>Quota</span><strong>{Math.round(storageUsage.bytes / 1024)} KB / {Math.round(storageUsage.quota / 1024 / 1024)} MB</strong></div>
                <div class="quota-bar"><span style={{ width: `${Math.min(100, storageUsage.percent)}%` }} /></div>
                <small>{storageUsage.objects} objects · {storageUsage.percent}%</small>
              </div>
            )}
            <form class="form" onSubmit={uploadObject}>
              <label class="field"><span>Upload object</span><input type="file" /></label>
              <button class="btn primary" type="submit" aria-label="Add"><Icon name="plus" />Upload</button>
            </form>
            <div class="stack">{objects.map((item) => (
              <button class={`list-card ${objectMetadata?.object_id === item.object_id ? "active" : ""}`} key={item.object_id} onClick={() => inspectObject(item)}>
                <Icon name="tools" /><span class="grow"><strong>{item.key}</strong><small>{item.content_type} · {item.size} bytes</small></span>
              </button>
            ))}{!objects.length && <p class="empty">No storage objects.</p>}</div>
          </section>
          <section class="panel">
            <header class="panel-head"><div><span class="eyebrow">Metadata</span><h2>{objectMetadata?.key || "Select an object"}</h2></div></header>
            {objectMetadata ? (
              <>
                <div class="kv-grid">
                  <div><span>Object ID</span><code>{objectMetadata.object_id}</code></div>
                  <div><span>Key</span><strong>{objectMetadata.key}</strong></div>
                  <div><span>Type</span><strong>{objectMetadata.content_type}</strong></div>
                  <div><span>Size</span><strong>{objectMetadata.size} bytes</strong></div>
                </div>
                <div class="toolbar">
                  <button class="btn ghost" onClick={() => downloadObject(objectMetadata)}>Download</button>
                  <button class="btn ghost danger" onClick={() => deleteObject(objectMetadata)}>Delete</button>
                </div>
              </>
            ) : <p class="empty">Select an object to view metadata, download or delete it.</p>}
          </section>
        </div>
      )}
    </div>
  );
}
