import { useEffect, useMemo, useState } from "preact/hooks";
import { api, ApiError } from "./api";
import { Icon } from "./components/Icon";
import { navigate, usePathname } from "./router";
import type { NavItem, Principal } from "./types";
import { ChatPage } from "./pages/ChatPage";
import { AgentsPage } from "./pages/AgentsPage";
import { ToolsPage } from "./pages/ToolsPage";
import { KnowledgePage } from "./pages/KnowledgePage";
import { AutomationsPage } from "./pages/AutomationsPage";
import { DevicesPage } from "./pages/DevicesPage";
import { PermissionsPage } from "./pages/PermissionsPage";
import { OperationsPage } from "./pages/OperationsPage";
import { SettingsPage } from "./pages/SettingsPage";
import { AuthPage } from "./pages/AuthPage";

const NAV: NavItem[] = [
  { id: "chat", label: "Chat", path: "/app/chat", icon: "chat" },
  { id: "agents", label: "Agents", path: "/app/agents", icon: "agents" },
  { id: "tools", label: "Tools", path: "/app/tools", icon: "tools" },
  { id: "knowledge", label: "Knowledge", path: "/app/knowledge", icon: "knowledge" },
  { id: "automations", label: "Automations", path: "/app/automations", icon: "automations" },
  { id: "devices", label: "Devices", path: "/app/devices", icon: "devices" },
  { id: "permissions", label: "Permissions", path: "/app/permissions", icon: "permissions" },
  { id: "operations", label: "Operations", path: "/app/operations", icon: "operations", admin: true },
  { id: "settings", label: "Settings", path: "/app/settings", icon: "settings" },
];

function currentSection(path: string): string {
  const part = path.split("/")[2] || "chat";
  return NAV.some((item) => item.id === part) ? part : "chat";
}

export function App() {
  const path = usePathname();
  const [user, setUser] = useState<Principal | null>(null);
  const [loading, setLoading] = useState(!/^\/(login|setup|forgot)/.test(path));
  const [theme, setTheme] = useState(localStorage.getItem("vira-theme") || "system");
  const [palette, setPalette] = useState(false);
  const [mobileNav, setMobileNav] = useState(false);
  const [health, setHealth] = useState<string>("checking");

  useEffect(() => {
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const resolve = () => {
      document.documentElement.dataset.theme =
        theme === "system" ? (media.matches ? "dark" : "light") : theme;
    };
    resolve();
    localStorage.setItem("vira-theme", theme);
    media.addEventListener("change", resolve);
    return () => media.removeEventListener("change", resolve);
  }, [theme]);

  useEffect(() => {
    let cancelled = false;
    api<Principal>("/api/v1/auth/me")
      .then((principal) => { if (!cancelled) setUser(principal); })
      .catch(() => { if (!cancelled) setUser(null); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [path]);

  useEffect(() => {
    api<any>("/api/v1/system/health")
      .then((value) => setHealth(value.status || "healthy"))
      .catch(() => setHealth("unreachable"));
  }, []);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault(); setPalette((value) => !value);
      }
      if (event.key === "Escape") { setPalette(false); setMobileNav(false); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => { setMobileNav(false); }, [path]);

  const isAuthRoute = /^\/(login|setup|forgot)/.test(path);
  if (isAuthRoute) {
    return <AuthPage mode={path.includes("setup") ? "setup" : path.includes("forgot") ? "forgot" : "login"} />;
  }
  if (loading) {
    return <div class="boot"><div class="boot-mark">VIRA</div><div class="spinner" /></div>;
  }
  if (!user) {
    return <AuthPage mode="login" />;
  }

  const section = currentSection(path);
  const nav = NAV.filter((item) => !item.admin || user.roles.includes("admin"));
  const title = nav.find((item) => item.id === section)?.label || "Chat";

  async function logout() {
    await api("/api/v1/auth/logout", { method: "POST" }).catch(() => undefined);
    window.location.href = "/login";
  }

  return (
    <div class={`shell ${mobileNav ? "nav-open" : ""}`}>
      <aside class="sidebar">
        <a class="brand" href="/app/chat" onClick={(event) => { event.preventDefault(); navigate("/app/chat"); }}>
          <span class="brand-mark">V</span><span><strong>VIRA</strong><small>Local AI workspace</small></span>
        </a>
        <nav class="nav">
          {nav.map((item) => (
            <a key={item.id} href={item.path}
              class={`nav-item ${section === item.id ? "active" : ""}`}
              onClick={(event) => { event.preventDefault(); navigate(item.path); }}>
              <Icon name={item.icon} /><span>{item.label}</span>
            </a>
          ))}
        </nav>
        <div class="sidebar-foot">
          <button class="btn ghost wide" onClick={() => setPalette(true)}>
            <Icon name="search" /><span>Command</span><kbd>⌘K</kbd>
          </button>
          <div class="user-chip">
            <span class="avatar">{(user.username || "?").charAt(0).toUpperCase()}</span>
            <span class="user-meta"><strong>{user.username}</strong><small>{user.roles.join(" · ")}</small></span>
            <button class="icon-btn" title="Sign out" onClick={logout}><Icon name="logout" /></button>
          </div>
        </div>
      </aside>
      <div class="main">
        <header class="topbar">
          <button class="icon-btn menu-only" onClick={() => setMobileNav((v) => !v)}><Icon name="menu" /></button>
          <div class="page-id"><span class="eyebrow">VIRA Console</span><h1>{title}</h1></div>
          <div class="top-actions">
            <button class="search-button" onClick={() => setPalette(true)}>
              <Icon name="search" /><span>Search or jump to…</span><kbd>⌘K</kbd>
            </button>
            <span class={`status ${health === "healthy" ? "ok" : health === "checking" ? "" : "bad"}`}>
              <i />{health === "healthy" ? "Operational" : health}
            </span>
            <button class="icon-btn" title="Toggle appearance" onClick={() => setTheme(
              theme === "system" ? "light" : theme === "light" ? "dark" : "system")}>
              <Icon name={theme === "dark" ? "moon" : theme === "light" ? "sun" : "settings"} />
            </button>
          </div>
        </header>
        <main class="content">
          {section === "chat" && <ChatPage />}
          {section === "agents" && <AgentsPage user={user} />}
          {section === "tools" && <ToolsPage />}
          {section === "knowledge" && <KnowledgePage />}
          {section === "automations" && <AutomationsPage user={user} />}
          {section === "devices" && <DevicesPage />}
          {section === "permissions" && <PermissionsPage user={user} />}
          {section === "operations" && <OperationsPage user={user} />}
          {section === "settings" && <SettingsPage user={user} theme={theme} setTheme={setTheme} />}
        </main>
      </div>
      {palette && (
        <CommandPalette nav={nav} close={() => setPalette(false)} logout={logout}
          newChat={() => { setPalette(false); navigate("/app/chat"); }} />
      )}
    </div>
  );
}

function CommandPalette({ nav, close, logout, newChat }: {
  nav: NavItem[]; close: () => void; logout: () => void; newChat: () => void;
}) {
  const [query, setQuery] = useState("");
  const commands = useMemo(() => [
    { label: "New chat", icon: "plus", run: newChat },
    ...nav.map((item) => ({ label: `Go to ${item.label}`, icon: item.icon, run: () => { close(); navigate(item.path); } })),
    { label: "Sign out", icon: "logout", run: logout },
  ].filter((item) => item.label.toLowerCase().includes(query.toLowerCase())), [query, nav, newChat]);
  return (
    <div class="palette-scrim" onClick={close}>
      <div class="palette" onClick={(event) => event.stopPropagation()}>
        <div class="palette-input"><Icon name="search" /><input autoFocus placeholder="Jump to a page or action…"
          value={query} onInput={(event) => setQuery((event.target as HTMLInputElement).value)} /></div>
        <div class="palette-list">
          {commands.map((command) => (
            <button key={command.label} class="palette-item" onClick={command.run}>
              <Icon name={command.icon} /><span>{command.label}</span>
            </button>
          ))}
        </div>
        <div class="palette-foot"><kbd>↑</kbd><kbd>↓</kbd> navigate · <kbd>esc</kbd> close</div>
      </div>
    </div>
  );
}
