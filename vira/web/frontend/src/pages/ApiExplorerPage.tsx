import { useEffect, useMemo, useState } from "preact/hooks";
import { Icon } from "../components/Icon";

type ApiOperation = {
  path: string;
  method: string;
  summary: string;
  tags: string[];
  operation: any;
};

export function ApiExplorerPage() {
  const [schema, setSchema] = useState<any>(null);
  const [query, setQuery] = useState("");
  const [method, setMethod] = useState("all");
  const [selected, setSelected] = useState<ApiOperation | null>(null);
  const [pathValues, setPathValues] = useState<Record<string, string>>({});
  const [queryValues, setQueryValues] = useState<Record<string, string>>({});
  const [bodyText, setBodyText] = useState("");
  const [allowMutation, setAllowMutation] = useState(false);
  const [response, setResponse] = useState<any>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    fetch("/openapi.json")
      .then((result) => result.json())
      .then(setSchema)
      .catch((err) => setError(err instanceof Error ? err.message : "OpenAPI load failed"));
  }, []);

  const routes = useMemo(() => {
    if (!schema?.paths) return [];
    return Object.entries(schema.paths).flatMap(([path, operations]: any) =>
      Object.entries(operations).map(([verb, operation]: any) => ({
        path,
        method: verb.toUpperCase(),
        summary: operation.summary || "",
        tags: operation.tags || [],
        operation,
      })));
  }, [schema]);

  const visible = routes.filter((route) =>
    (method === "all" || route.method === method)
    && (!query || `${route.method} ${route.path} ${route.summary}`.toLowerCase().includes(query.toLowerCase())));

  const methods = ["all", ...Array.from(new Set(routes.map((route) => route.method)))];

  function choose(route: ApiOperation) {
    setSelected(route);
    setPathValues({});
    setQueryValues({});
    setResponse(null);
    setError("");
    setAllowMutation(false);
    const example = route.operation.requestBody?.content?.["application/json"]?.example
      || route.operation.requestBody?.content?.["application/json"]?.schema?.example;
    setBodyText(example ? JSON.stringify(example, null, 2) : "");
  }

  function buildUrl(): string {
    if (!selected) return "";
    let url = selected.path;
    for (const [name, value] of Object.entries(pathValues)) {
      url = url.replace(`{${name}}`, encodeURIComponent(value));
    }
    const search = new URLSearchParams();
    for (const [name, value] of Object.entries(queryValues)) {
      if (value) search.set(name, value);
    }
    return search.toString() ? `${url}?${search.toString()}` : url;
  }

  async function execute() {
    if (!selected) return;
    if (!["GET", "HEAD"].includes(selected.method) && !allowMutation) {
      setError("Confirm the mutation checkbox before executing this request.");
      return;
    }
    setBusy(true); setError(""); setResponse(null);
    const started = performance.now();
    try {
      const hasBody = bodyText.trim() && !["GET", "HEAD"].includes(selected.method);
      const result = await fetch(buildUrl(), {
        method: selected.method,
        credentials: "include",
        headers: hasBody ? { "Content-Type": "application/json" } : {},
        body: hasBody ? bodyText : undefined,
      });
      const elapsed = Math.round(performance.now() - started);
      const contentType = result.headers.get("content-type") || "";
      const text = await result.text();
      let body: any = text;
      if (contentType.includes("application/json")) {
        try { body = JSON.parse(text); } catch { body = text; }
      }
      setResponse({
        status: result.status,
        statusText: result.statusText,
        elapsed,
        contentType,
        body,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Request failed");
    } finally {
      setBusy(false);
    }
  }

  async function copyCurl() {
    if (!selected) return;
    const body = bodyText.trim() && !["GET", "HEAD"].includes(selected.method)
      ? ` \\\n  -H 'Content-Type: application/json' \\\n  --data '${bodyText.replaceAll("'", "'\\''")}'`
      : "";
    await navigator.clipboard.writeText(
      `curl -i -X ${selected.method} '${location.origin}${buildUrl()}' \\\n  -b 'vira_session=...'${body}`
    ).catch(() => undefined);
  }

  function parameters(location: string): any[] {
    return (selected?.operation.parameters || []).filter((param: any) => param.in === location);
  }

  return (
    <div class="two-col api-explorer">
      <section class="panel">
        <header class="panel-head"><div><span class="eyebrow">Contract</span><h2>API explorer</h2></div>
          <span class="count">{routes.length} operations</span></header>
        <div class="toolbar wrap">
          <select value={method} onChange={(e) => setMethod((e.target as HTMLSelectElement).value)}>
            {methods.map((item) => <option key={item} value={item}>{item}</option>)}
          </select>
          <input placeholder="Filter routes" value={query} onInput={(e) => setQuery((e.target as HTMLInputElement).value)} />
        </div>
        {error && <p class="error-text">{error}</p>}
        <div class="stack">
          {visible.map((route) => (
            <button class={`list-card ${selected?.path === route.path && selected?.method === route.method ? "active" : ""}`}
              key={`${route.method}:${route.path}`} onClick={() => choose(route)}>
              <span class={`badge method ${route.method.toLowerCase()}`}>{route.method}</span>
              <span class="grow"><code>{route.path}</code><small>{route.summary || route.tags.join(", ")}</small></span>
              <Icon name="chevron" />
            </button>
          ))}
        </div>
      </section>

      <section class="panel">
        {selected ? (
          <>
            <header class="panel-head"><div><span class="eyebrow">{selected.tags.join(" · ") || "API"}</span><h2>{selected.method} {selected.path}</h2></div>
              <button class="btn ghost" onClick={copyCurl}><Icon name="send" />Copy curl</button></header>
            <p>{selected.summary || "No summary."}</p>

            {parameters("path").length > 0 && (
              <>
                <div class="section-head"><h3>Path parameters</h3></div>
                <div class="form-row">{parameters("path").map((param) => (
                  <label class="field grow" key={param.name}><span>{param.name}{param.required ? " *" : ""}</span>
                    <input value={pathValues[param.name] || ""} onInput={(e) => setPathValues((current) => ({ ...current, [param.name]: (e.target as HTMLInputElement).value }))} /></label>
                ))}</div>
              </>
            )}

            {parameters("query").length > 0 && (
              <>
                <div class="section-head"><h3>Query parameters</h3></div>
                <div class="form-row">{parameters("query").map((param) => (
                  <label class="field grow" key={param.name}><span>{param.name}{param.required ? " *" : ""}</span>
                    <input value={queryValues[param.name] || ""} onInput={(e) => setQueryValues((current) => ({ ...current, [param.name]: (e.target as HTMLInputElement).value }))} /></label>
                ))}</div>
              </>
            )}

            {selected.operation.requestBody && (
              <>
                <div class="section-head"><h3>Request body</h3><span>JSON</span></div>
                <textarea class="editor compact" value={bodyText} onInput={(e) => setBodyText((e.target as HTMLTextAreaElement).value)} placeholder="{}" />
              </>
            )}

            <div class="toolbar wrap">
              {!["GET", "HEAD"].includes(selected.method) && (
                <label class="check-row"><input type="checkbox" checked={allowMutation} onChange={(e) => setAllowMutation((e.target as HTMLInputElement).checked)} /><span>I understand this request may change server state</span></label>
              )}
              <button class="btn primary" onClick={execute} disabled={busy}>{busy ? "Executing…" : "Execute request"}</button>
            </div>

            <div class="section-head"><h3>Resolved URL</h3></div>
            <pre class="config-view compact">{selected.method} {buildUrl()}</pre>

            {response && (
              <>
                <div class="section-head"><h3>Response</h3>
                  <span class={`badge ${response.status < 400 ? "ok" : "bad"}`}>{response.status} {response.statusText}</span>
                  <span class="count">{response.elapsed} ms · {response.contentType || "unknown type"}</span></div>
                <pre class="config-view compact response-view">{typeof response.body === "string" ? response.body : JSON.stringify(response.body, null, 2)}</pre>
              </>
            )}

            <div class="section-head"><h3>Parameters</h3><span>{selected.operation.parameters?.length || 0}</span></div>
            <div class="table-wrap"><table>
              <thead><tr><th>Name</th><th>In</th><th>Required</th><th>Type</th></tr></thead>
              <tbody>{(selected.operation.parameters || []).map((param: any) => (
                <tr key={`${param.in}:${param.name}`}><td>{param.name}</td><td>{param.in}</td>
                  <td>{param.required ? "yes" : "no"}</td><td>{param.schema?.type || "—"}</td></tr>
              ))}</tbody>
            </table></div>
          </>
        ) : <p class="empty">Select an operation to inspect and execute it.</p>}
      </section>
    </div>
  );
}
