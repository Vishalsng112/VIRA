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

  async function loadModels() {
    try { setModels(await api<any>("/api/v1/models")); }
    catch (err) { setError(err instanceof Error ? err.message : "Model catalog unavailable"); }
  }
  async function loadProviders() {
    try { setProviders(await api<any[]>("/api/v1/models/providers")); }
    catch { setProviders([]); }
  }
  useEffect(() => {
    api<any>("/api/v1/system/config").then(setConfig).catch((err) => setError(err.message));
    loadModels(); loadProviders();
  }, []);

  async function saveProvider(event: Event) {
    event.preventDefault(); setError(""); setNotice("");
    try {
      await api("/api/v1/models/providers", {
        method: "POST",
        body: JSON.stringify({
          name: providerName,
          type: providerType,
          base_url: providerUrl,
          api_key: providerKey,
          models: providerModels.split(",").map((item) => item.trim()).filter(Boolean),
          context_window: Number(providerContext || 0),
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
        {models ? (
          <>
            <div class="kv-grid">
              <div><span>Active model</span><strong>{models.default_model || "—"}</strong></div>
              <div><span>Provider</span><strong>{models.models?.find((item: any) => item.default)?.provider || "—"}</strong></div>
              <div><span>Context window</span><strong>{models.models?.find((item: any) => item.default)?.context_window?.toLocaleString() || "—"}</strong></div>
              <div><span>Status</span><strong>Ollama via local runtime</strong></div>
            </div>
            <div class="table-wrap"><table>
              <thead><tr><th>Model</th><th>Provider</th><th>Context</th><th>Available</th><th>Active</th><th></th></tr></thead>
              <tbody>{(models.models || []).map((model: any) => (
                <tr key={`${model.provider}:${model.name}`}>
                  <td><code>{model.name}</code></td><td>{model.provider}</td>
                  <td>{model.context_window ? model.context_window.toLocaleString() : "—"}</td>
                  <td><span class={`badge ${model.available ? "ok" : "bad"}`}>{model.available ? "yes" : "no"}</span></td>
                  <td><span class={`badge ${model.default ? "ok" : ""}`}>{model.default ? "active" : ""}</span></td>
                  <td>{!model.default && <button class="btn ghost" onClick={() => selectModel(model)}>Set active</button>}</td>
                </tr>
              ))}</tbody>
            </table></div>
          </>
        ) : <p class="empty">Model catalog unavailable.</p>}
      </section>

      <section class="panel">
        <header class="panel-head"><div><span class="eyebrow">Providers</span><h2>Provider configuration</h2></div>
          <span class="count">{providers.length}</span></header>
        <div class="stack">{providers.map((provider) => (
          <div class="kv" key={provider.name}><span><strong>{provider.name}</strong> · {provider.type}</span>
            <span>{provider.base_url || "default"} · {provider.models.join(", ")} · key {provider.has_api_key ? "set" : "none"}</span></div>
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
            <label class="field grow"><span>Models</span><input value={providerModels} onInput={(e) => setProviderModels((e.target as HTMLInputElement).value)} placeholder="qwen3.5:9b, qwen2.5-coder:14b" required /></label>
            <label class="field grow"><span>API key</span><input type="password" value={providerKey} onInput={(e) => setProviderKey((e.target as HTMLInputElement).value)} placeholder="leave blank to keep" /></label>
            <label class="field"><span>Context</span><input type="number" value={providerContext} onInput={(e) => setProviderContext((e.target as HTMLInputElement).value)} /></label>
          </div>
          <button class="btn primary" type="submit">Save provider</button>
        </form>
      </section>

      <section class="panel">
        <header class="panel-head"><div><span class="eyebrow">Server</span><h2>Configuration</h2></div></header>
        {error && <p class="error-text">{error}</p>}
        {config ? <pre class="config-view">{JSON.stringify(config, null, 2)}</pre> : <p class="empty">Configuration is available to administrators.</p>}
      </section>
    </div>
  );
}
