import { useEffect, useState } from "preact/hooks";
import { api } from "../api";
import { Icon } from "../components/Icon";
import type { Principal } from "../types";

export function SettingsPage({ user, theme, setTheme }: { user: Principal; theme: string; setTheme: (value: string) => void }) {
  const [config, setConfig] = useState<any>(null);
  const [models, setModels] = useState<any>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api<any>("/api/v1/system/config").then(setConfig).catch((err) => setError(err.message));
    api<any>("/api/v1/models").then(setModels).catch(() => undefined);
  }, []);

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
        <header class="panel-head"><div><span class="eyebrow">Runtime</span><h2>Models and providers</h2></div></header>
        {models ? (
          <div class="stack">
            <div class="kv"><span>Active model</span><code>{models.default_model || models.model || "—"}</code></div>
            {(models.models || []).map((model: any) => (
              <div class="list-card" key={model.name || model.model}><span class="grow"><strong>{model.name || model.model}</strong><small>{model.provider || ""}</small></span></div>
            ))}
          </div>
        ) : <p class="empty">Model catalog unavailable.</p>}
      </section>

      <section class="panel">
        <header class="panel-head"><div><span class="eyebrow">Server</span><h2>Configuration</h2></div></header>
        {error && <p class="error-text">{error}</p>}
        {config ? <pre class="config-view">{JSON.stringify(config, null, 2)}</pre> : <p class="empty">Configuration is available to administrators.</p>}
      </section>
    </div>
  );
}
