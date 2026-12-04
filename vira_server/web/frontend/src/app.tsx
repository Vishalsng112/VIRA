import { useEffect, useMemo, useState } from "preact/hooks";
import { api, ApiError } from "./api";
import { Icon } from "./components/Icon";
import { navigate, usePathname } from "./router";
import type { NavItem, Principal } from "./types";
import { OverviewPage } from "./pages/OverviewPage";
import { IntegrationsPage } from "./pages/IntegrationsPage";
import { ChatPage } from "./pages/ChatPage";
import { RunsPage } from "./pages/RunsPage";
import { AuditPage } from "./pages/AuditPage";
import { AdminPage } from "./pages/AdminPage";
import { ApiExplorerPage } from "./pages/ApiExplorerPage";
import { AgentsPage } from "./pages/AgentsPage";
import { ToolsPage } from "./pages/ToolsPage";
import { KnowledgePage } from "./pages/KnowledgePage";
import { WorkspacePage } from "./pages/WorkspacePage";
import { AutomationsPage } from "./pages/AutomationsPage";
import { DevicesPage } from "./pages/DevicesPage";
import { PermissionsPage } from "./pages/PermissionsPage";
import { OperationsPage } from "./pages/OperationsPage";
import { SettingsPage } from "./pages/SettingsPage";
import { AccountPage } from "./pages/AccountPage";
import { AuthPage } from "./pages/AuthPage";
import { setActiveOrganization, useActiveOrganization } from "./org";

const NAV: NavItem[] = [
  { id: "overview", label: "Overview", path: "/app/overview", icon: "operations" },
  { id: "chat", label: "Chat", path: "/app/chat", icon: "chat" },
  { id: "runs", label: "Runs", path: "/app/runs", icon: "automations" },
  { id: "agents", label: "Agents", path: "/app/agents", icon: "agents" },
  { id: "tools", label: "Tools", path: "/app/tools", icon: "tools" },
  { id: "knowledge", label: "Knowledge", path: "/app/knowledge", icon: "knowledge" },
  { id: "automations", label: "Automations", path: "/app/automations", icon: "automations" },
  { id: "devices", label: "Devices", path: "/app/devices", icon: "devices" },
  { id: "permissions", label: "Permissions", path: "/app/permissions", icon: "permissions" },
  { id: "workspaces", label: "Workspaces", path: "/app/workspaces", icon: "knowledge" },
  { id: "integrations", label: "Integrations", path: "/app/integrations", icon: "tools" },
  { id: "operations", label: "Operations", path: "/app/operations", icon: "operations", admin: true },
  { id: "audit", label: "Audit", path: "/app/audit", icon: "permissions", admin: true },
  { id: "admin", label: "Administration", path: "/app/admin", icon: "agents", admin: true },
  { id: "api", label: "API Explorer", path: "/app/api", icon: "tools" },
  { id: "account", label: "Account", path: "/app/account", icon: "agents" },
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

  useEffect(() => {
    setMobileNav(false);
    const timer = window.setTimeout(() => {
      const content = document.querySelector(".content");
      if (content) content.scrollTop = 0;
      window.scrollTo(0, 0);
    }, 0);
    return () => window.clearTimeout(timer);
  }, [path]);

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
      <a class="skip-link" href="#main-content">Skip to main content</a>
      {mobileNav && <button class="nav-scrim" aria-label="Close navigation" onClick={() => setMobileNav(false)} />}
      <aside class="sidebar" id="main-navigation" aria-label="Main navigation">
        <button class="icon-btn nav-close" aria-label="Close navigation" onClick={() => setMobileNav(false)}><Icon name="close" /></button>
        <a class="brand" href="/app/chat" onClick={(event) => { event.preventDefault(); navigate("/app/chat"); }}>
          <span class="brand-mark">V</span><span><strong>VIRA</strong><small>Local AI workspace</small></span>
        </a>
        <nav class="nav" aria-label="Sections">
          {nav.map((item) => (
            <a key={item.id} href={item.path}
              class={`nav-item ${section === item.id ? "active" : ""}`}
              aria-current={section === item.id ? "page" : undefined}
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
            <button class="icon-btn" title="Sign out" aria-label="Sign out" onClick={logout}><Icon name="logout" /></button>
          </div>
        </div>
      </aside>
      <div class="main">
        <header class="topbar">
          <button class="icon-btn menu-only" aria-label={mobileNav ? "Close navigation" : "Open navigation"}
            aria-expanded={mobileNav} aria-controls="main-navigation" onClick={() => setMobileNav((v) => !v)}><Icon name="menu" /></button>
          <div class="page-id"><span class="eyebrow">VIRA Console</span><h1>{title}</h1></div>
          <div class="top-actions">
            <button class="search-button" onClick={() => setPalette(true)}>
              <Icon name="search" /><span>Search or jump to…</span><kbd>⌘K</kbd>
            </button>
            <OrgSwitcher />
            <NotificationBell />
            <span class={`status ${health === "healthy" ? "ok" : health === "checking" ? "" : "bad"}`}>
              <i />{health === "healthy" ? "Operational" : health}
            </span>
            <button class="icon-btn" title="Toggle appearance" aria-label="Toggle appearance" onClick={() => setTheme(
              theme === "system" ? "light" : theme === "light" ? "dark" : "system")}>
              <Icon name={theme === "dark" ? "moon" : theme === "light" ? "sun" : "settings"} />
            </button>
          </div>
        </header>
        <main class="content" id="main-content" tabindex={-1}>
          {section === "overview" && <OverviewPage />}
          {section === "chat" && <ChatPage />}
          {section === "runs" && <RunsPage />}
          {section === "agents" && <AgentsPage user={user} />}
          {section === "tools" && <ToolsPage />}
          {section === "knowledge" && <KnowledgePage />}
          {section === "automations" && <AutomationsPage user={user} />}
          {section === "devices" && <DevicesPage />}
          {section === "permissions" && <PermissionsPage user={user} />}
          {section === "workspaces" && <WorkspacePage />}
          {section === "integrations" && <IntegrationsPage user={user} />}
          {section === "operations" && <OperationsPage user={user} />}
          {section === "audit" && <AuditPage />}
          {section === "admin" && <AdminPage user={user} />}
          {section === "api" && <ApiExplorerPage />}
          {section === "account" && <AccountPage user={user} />}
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

function NotificationBell() {
  const [unread, setUnread] = useState(0);
  useEffect(() => {
    const load = () => api<any[]>("/api/v1/notifications?limit=100")
      .then((items) => setUnread((items || []).filter((item) => !item.read).length))
      .catch(() => undefined);
    load();
    const timer = window.setInterval(load, 60000);
    return () => window.clearInterval(timer);
  }, []);
  return (
    <button class="icon-btn notification-bell" aria-label={`Notifications, ${unread} unread`} title={`${unread} unread notifications`}
      onClick={() => navigate("/app/account")}>
      <Icon name="automations" />
      {unread > 0 && <span class="notification-badge">{unread > 99 ? "99+" : unread}</span>}
    </button>
  );
}

function OrgSwitcher() {
  const active = useActiveOrganization();
  const [organizations, setOrganizations] = useState<any[]>([]);
  useEffect(() => {
    api<any[]>("/api/v1/organizations").then((items) => setOrganizations(items || [])).catch(() => undefined);
  }, []);
  return (
    <label class="org-switcher" title="Active organization">
      <Icon name="agents" />
      <select value={active} onChange={(event) => setActiveOrganization((event.target as HTMLSelectElement).value)}>
        <option value="">Personal</option>
        {organizations.map((organization) => (
          <option key={organization.organization_id} value={organization.organization_id}>{organization.name}</option>
        ))}
      </select>
    </label>
  );
}

function CommandPalette({ nav, close, logout, newChat }: {
  nav: NavItem[]; close: () => void; logout: () => void; newChat: () => void;
}) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<any[]>([]);
  const [active, setActive] = useState(0);
  const [searching, setSearching] = useState(false);

  useEffect(() => {
    const term = query.trim();
    if (term.length < 2) { setResults([]); setSearching(false); return; }
    setSearching(true);
    const timer = window.setTimeout(() => {
      api<any>(`/api/v1/search?q=${encodeURIComponent(term)}&limit=6`)
        .then((data) => {
          setResults((data.groups || []).flatMap((group: any) =>
            (group.items || []).map((item: any) => ({
              label: item.title,
              subtitle: item.subtitle || group.label,
              type: item.type,
              icon: iconForType(item.type),
              run: () => { close(); navigate(item.url); },
            }))));
        })
        .catch(() => setResults([]))
        .finally(() => setSearching(false));
    }, 180);
    return () => window.clearTimeout(timer);
  }, [query]);

  const commands = useMemo(() => [
    { label: "New chat", subtitle: "Start a conversation", type: "action", icon: "plus", run: newChat },
    ...nav.map((item) => ({
      label: `Go to ${item.label}`, subtitle: item.path, type: "page", icon: item.icon,
      run: () => { close(); navigate(item.path); },
    })),
    { label: "Sign out", subtitle: "End this session", type: "action", icon: "logout", run: logout },
  ], [nav, newChat]);

  const items = query.trim()
    ? [
        ...results,
        ...commands.filter((item) => item.label.toLowerCase().includes(query.toLowerCase())),
      ].slice(0, 20)
    : commands;

  useEffect(() => { setActive(0); }, [query, results.length]);

  function onKeyDown(event: KeyboardEvent) {
    if (event.key === "ArrowDown") {
      event.preventDefault(); setActive((value) => Math.min(items.length - 1, value + 1));
    } else if (event.key === "ArrowUp") {
      event.preventDefault(); setActive((value) => Math.max(0, value - 1));
    } else if (event.key === "Enter") {
      event.preventDefault(); items[active]?.run();
    }
  }

  return (
    <div class="palette-scrim" onClick={close}>
      <div class="palette" onClick={(event) => event.stopPropagation()}>
        <div class="palette-input"><Icon name="search" /><input autoFocus
          placeholder="Search agents, tools, knowledge, devices, runs…"
          value={query}
          onInput={(event) => setQuery((event.target as HTMLInputElement).value)}
          onKeyDown={onKeyDown} /></div>
        <div class="palette-list">
          {query.trim().length >= 2 && (
            <div class="palette-label">
              {searching ? "Searching…" : `${results.length} result${results.length === 1 ? "" : "s"}`}
            </div>
          )}
          {items.map((command, index) => (
            <button key={`${command.type}:${command.label}:${index}`}
              class={`palette-item ${index === active ? "active" : ""}`}
              onMouseEnter={() => setActive(index)}
              onClick={command.run}>
              <Icon name={command.icon} />
              <span class="grow"><strong>{command.label}</strong><small>{command.subtitle}</small></span>
              <span class="badge">{command.type}</span>
            </button>
          ))}
          {!items.length && <p class="empty">No matches.</p>}
        </div>
        <div class="palette-foot"><kbd>↑</kbd><kbd>↓</kbd> navigate · <kbd>enter</kbd> open · <kbd>esc</kbd> close</div>
      </div>
    </div>
  );
}

function iconForType(type: string): string {
  return {
    agent: "agents",
    tool: "tools",
    knowledge: "knowledge",
    device: "devices",
    conversation: "chat",
    workspace: "knowledge",
    run: "automations",
    workflow: "automations",
  }[type] || "search";
}
