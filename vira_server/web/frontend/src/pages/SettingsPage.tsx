import { useEffect, useState } from "preact/hooks";
import { api } from "../api";
import { Icon } from "../components/Icon";
import type { Principal } from "../types";

export function SettingsPage({ user, theme, setTheme }: { user: Principal; theme: string; setTheme: (value: string) => void }) {
  const [config, setConfig] = useState<any>(null);
  const [models, setModels] = useState<any>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [providers, setProviders] = useState<any[]>([]);
  const [providerName, setProviderName] = useState("");
  const [providerType, setProviderType] = useState("ollama");
  const [providerUrl, setProviderUrl] = useState("http://127.0.0.1:11434");
  const [providerKey, setProviderKey] = useState("");
  const [providerModels, setProviderModels] = useState("");
  const [providerContext, setProviderContext] = useState("32768");
  const [providerOptions, setProviderOptions] = useState("{}");
  const [providerKeepAlive, setProviderKeepAlive] = useState("");
  const [providerThink, setProviderThink] = useState("default");
  const admin = user.roles.includes("admin");

  async function loadModels() {
    try { setModels(await api<any>("/api/v1/models")); }
    catch (err) { setError(err instanceof Error ? err.message : "Model catalog unavailable"); }
  }
  async function loadProviders() {
    try { setProviders(await api<any[]>("/api/v1/models/providers")); }
    catch { setProviders([]); }
  }
  useEffect(() => {
    loadModels();
    if (!admin) return;
    api<any>("/api/v1/system/config").then(setConfig).catch((err) => setError(err.message));
    loadProviders();
  }, [admin]);

  async function saveProvider(event: Event) {
    event.preventDefault(); setError(""); setNotice("");
    try {
      let options: Record<string, unknown> = {};
      if (providerOptions.trim()) {
        try { options = JSON.parse(providerOptions); }
        catch { throw new Error("Ollama options must be valid JSON"); }
      }
      const keepAlive = providerKeepAlive.trim();
      await api("/api/v1/models/providers", {
        method: "POST",
        body: JSON.stringify({
          name: providerName,
          type: providerType,
          base_url: providerUrl,
          api_key: providerKey,
          models: providerModels.split(",").map((item) => item.trim()).filter(Boolean),
          context_window: Number(providerContext || 0),
          options,
          keep_alive: keepAlive ? (/^\d+$/.test(keepAlive) ? Number(keepAlive) : keepAlive) : null,
          think: providerThink === "default" ? null : providerThink === "true",
        }),
      });
      setProviderKey(""); setNotice("Provider saved.");
      await Promise.all([loadProviders(), loadModels()]);
    } catch (err) { setError(err instanceof Error ? err.message : "Provider save failed"); }
  }
  async function selectModel(model: any) {
    setError(""); setNotice("");
    try {
      await api("/api/v1/models/select", {
        method: "POST",
        body: JSON.stringify({ provider: model.provider, model: model.name }),
      });
      setNotice(`Active model set to ${model.name}.`);
      await loadModels();
    } catch (err) { setError(err instanceof Error ? err.message : "Model selection failed"); }
  }
  function fillProviderForm(provider: any) {
    setProviderName(provider.name || "");
    setProviderType(provider.type || "ollama");
    setProviderUrl(provider.base_url || "");
    setProviderModels((provider.models || []).join(", "));
    setProviderContext(String(provider.context_window ?? 0));
    setProviderOptions(JSON.stringify(provider.options || {}, null, 2));
    setProviderKeepAlive(provider.keep_alive == null ? "" : String(provider.keep_alive));
    setProviderThink(provider.think == null ? "default" : provider.think ? "true" : "false");
  }
  useEffect(() => {
    if (providerName || providers.length === 0 || !models) return;
    const activeName = models?.models?.find((item: any) => item.default)?.provider;
    fillProviderForm(providers.find((item: any) => item.name === activeName) || providers[0]);
  }, [providers, models, providerName]);

  const activeModel = models?.models?.find((item: any) => item.default);
  const activeProvider = providers.find((item: any) => item.name === activeModel?.provider);
  const activeOptions = activeProvider?.options || {};
  const effectiveContext = activeOptions.num_ctx ?? activeModel?.context_window;

  return (
    <div class="page settings-page">
      <section class="panel">
        <header class="panel-head"><div><span class="eyebrow">Account</span><h2>{user.username}</h2></div><span class="badge">{user.roles.join(", ")}</span></header>
        <div class="kv-grid">
          <div><span>User ID</span><strong>{user.user_id}</strong></div>
          <div><span>Roles</span><strong>{user.roles.join(", ")}</strong></div>
          <div><span>Session</span><strong>Cookie session</strong></div>
        </div>
      </section>

      <section class="panel">
        <header class="panel-head"><div><span class="eyebrow">Appearance</span><h2>Theme</h2></div></header>
        <div class="theme-choice">
          <button class={`theme-card ${theme === "system" ? "active" : ""}`} onClick={() => setTheme("system")}><Icon name="settings" /><span>System</span><small>Follows macOS</small></button>
          <button class={`theme-card ${theme === "light" ? "active" : ""}`} onClick={() => setTheme("light")}><Icon name="sun" /><span>Light</span></button>
          <button class={`theme-card ${theme === "dark" ? "active" : ""}`} onClick={() => setTheme("dark")}><Icon name="moon" /><span>Dark</span></button>
        </div>
      </section>

      <section class="panel">
        <header class="panel-head"><div><span class="eyebrow">Runtime</span><h2>Models and providers</h2></div>
          <span class="badge">{models?.models?.length || 0} models</span></header>
        {error && <p class="error-text">{error}</p>}
        {notice && <p class="notice success">{notice}</p>}
        {!admin && <p class="hint">Model selection and provider configuration require an administrator account.</p>}
        {models ? (
          <>
            <div class="kv-grid">
              <div><span>Active model</span><strong>{activeModel?.name || "—"}</strong></div>
              <div><span>Provider</span><strong>{activeModel?.provider || "—"}</strong></div>
              <div><span>Context (num_ctx)</span><strong>{effectiveContext ? Number(effectiveContext).toLocaleString() : "—"}</strong></div>
              <div><span>Thinking</span><strong>{activeProvider ? (activeProvider.think == null ? "model default" : activeProvider.think ? "on" : "off") : "—"}</strong></div>
              <div><span>Keep alive</span><strong>{activeProvider?.keep_alive ?? "Ollama default"}</strong></div>
              <div><span>Status</span><strong>Ollama via local runtime</strong></div>
              <div><span>Ollama options</span><strong><code>{JSON.stringify(activeOptions)}</code></strong></div>
            </div>
            <div class="table-wrap"><table>
              <thead><tr><th>Model</th><th>Provider</th><th>Max context</th><th>Available</th><th>Active</th><th></th></tr></thead>
              <tbody>{(models.models || []).map((model: any) => (
                <tr key={`${model.provider}:${model.name}`}>
                  <td><code>{model.name}</code></td><td>{model.provider}</td>
                  <td>{model.context_window ? model.context_window.toLocaleString() : "—"}</td>
                  <td><span class={`badge ${model.available ? "ok" : "bad"}`}>{model.available ? "yes" : "no"}</span></td>
                  <td><span class={`badge ${model.default ? "ok" : ""}`}>{model.default ? "active" : ""}</span></td>
                  <td>{admin && !model.default && <button class="btn ghost" onClick={() => selectModel(model)}>Set active</button>}</td>
                </tr>
              ))}</tbody>
            </table></div>
            <p class="hint">Models are discovered from Ollama when this page loads.</p>
          </>
        ) : <p class="empty">Model catalog unavailable.</p>}
      </section>

      {admin && <section class="panel">
        <header class="panel-head"><div><span class="eyebrow">Providers</span><h2>Provider configuration</h2></div>
          <span class="count">{providers.length}</span></header>
        <div class="stack">{providers.map((provider) => (
          <div class="kv" key={provider.name}>
            <span><strong>{provider.name}</strong> · {provider.type}<br /><span class="hint">options {JSON.stringify(provider.options || {})}</span></span>
            <span>{provider.base_url || "default"} · {provider.models.join(", ")} · key {provider.has_api_key ? "set" : "none"} · think {provider.think == null ? "model default" : provider.think ? "on" : "off"} · keep {provider.keep_alive ?? "default"}</span>
            <button class="btn ghost" onClick={() => fillProviderForm(provider)}>Edit</button>
          </div>
        ))}</div>
        <form class="form" onSubmit={saveProvider}>
          <div class="form-row">
            <label class="field grow"><span>Name</span><input value={providerName} onInput={(e) => setProviderName((e.target as HTMLInputElement).value)} required placeholder="local" /></label>
            <label class="field"><span>Type</span><select value={providerType} onChange={(e) => setProviderType((e.target as HTMLSelectElement).value)}>
              <option value="ollama">ollama</option><option value="openai">openai</option><option value="anthropic">anthropic</option>
            </select></label>
            <label class="field grow"><span>Base URL</span><input value={providerUrl} onInput={(e) => setProviderUrl((e.target as HTMLInputElement).value)} /></label>
          </div>
          <div class="form-row">
            <label class="field grow"><span>Configured models</span><input value={providerModels} onInput={(e) => setProviderModels((e.target as HTMLInputElement).value)} placeholder="qwen3.5:9b" required /></label>
            <label class="field grow"><span>API key</span><input type="password" value={providerKey} onInput={(e) => setProviderKey((e.target as HTMLInputElement).value)} placeholder="leave blank to keep" /></label>
            <label class="field"><span>Context</span><input type="number" value={providerContext} onInput={(e) => setProviderContext((e.target as HTMLInputElement).value)} /></label>
          </div>
          <div class="form-row">
            <label class="field grow"><span>Ollama options (JSON)</span>
              <textarea class="editor compact" rows={4} value={providerOptions} onInput={(e) => setProviderOptions((e.target as HTMLTextAreaElement).value)} placeholder='{"num_ctx": 32768, "top_p": 0.9, "repeat_penalty": 1.05}' />
              <span class="hint">Provider options are final. Agents cannot override them.</span>
            </label>
          </div>
          <div class="form-row">
            <label class="field grow"><span>Keep alive</span><input value={providerKeepAlive} onInput={(e) => setProviderKeepAlive((e.target as HTMLInputElement).value)} placeholder="30m (blank = Ollama default)" /></label>
            <label class="field"><span>Thinking</span><select value={providerThink} onChange={(e) => setProviderThink((e.target as HTMLSelectElement).value)}>
              <option value="default">model default</option><option value="false">off</option><option value="true">on</option>
            </select></label>
          </div>
          <button class="btn primary" type="submit">Save provider</button>
        </form>
      </section>}

      <section class="panel">
        <header class="panel-head"><div><span class="eyebrow">Server</span><h2>Configuration</h2></div></header>
        {error && <p class="error-text">{error}</p>}
        {config ? <pre class="config-view">{JSON.stringify(config, null, 2)}</pre> : <p class="empty">Configuration is available to administrators.</p>}
      </section>
    </div>
  );
}
