import { useEffect, useState } from "preact/hooks";
import { api } from "../api";
import { Icon } from "../components/Icon";
import type { Principal } from "../types";

type Tab = "account" | "notifications";

export function AccountPage({ user }: { user: Principal }) {
  const [tab, setTab] = useState<Tab>("account");
  const [notifications, setNotifications] = useState<any[]>([]);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [confirmDelete, setConfirmDelete] = useState("");
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");

  async function loadNotifications() {
    try { setNotifications(await api<any[]>("/api/v1/notifications?limit=100")); }
    catch (err) { setError(err instanceof Error ? err.message : "Notification load failed"); }
  }
  useEffect(() => { if (tab === "notifications") loadNotifications(); }, [tab]);

  async function changePassword(event: Event) {
    event.preventDefault();
    setError(""); setMessage("");
    const form = event.currentTarget as HTMLFormElement;
    const values = Object.fromEntries(new FormData(form).entries());
    try {
      await api("/api/v1/auth/password/change", {
        method: "POST",
        body: JSON.stringify({
          current_password: values.current_password,
          new_password: values.new_password,
        }),
      });
      setMessage("Password changed. Signing you out…");
      setTimeout(() => { window.location.href = "/login"; }, 1200);
    } catch (err) { setError(err instanceof Error ? err.message : "Password change failed"); }
  }
  async function revokeSessions() {
    if (!confirm("Revoke all sessions, including this one?")) return;
    try {
      const result = await api<any>("/api/v1/auth/sessions/revoke-all", { method: "POST" });
      setMessage(`${result.revoked || 0} session(s) revoked. Signing you out…`);
      setTimeout(() => { window.location.href = "/login"; }, 1200);
    } catch (err) { setError(err instanceof Error ? err.message : "Revoke failed"); }
  }
  async function exportAccount() {
    const response = await fetch("/api/v1/account/export", { credentials: "include" });
    if (!response.ok) { setError("Export failed"); return; }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `vira-account-${user.username}.json`;
    link.click();
    URL.revokeObjectURL(url);
  }
  async function deleteAccount() {
    if (confirmDelete !== user.username) { setError("Type your username to confirm deletion."); return; }
    try {
      await api("/api/v1/account", { method: "DELETE" });
      window.location.href = "/login";
    } catch (err) { setError(err instanceof Error ? err.message : "Delete failed"); }
  }
  async function markRead(id: string) {
    await api(`/api/v1/notifications/${encodeURIComponent(id)}/read`, { method: "POST" }).catch((err) => setError(err.message));
    await loadNotifications();
  }
  async function createNotification(event: Event) {
    event.preventDefault();
    try {
      await api("/api/v1/notifications", { method: "POST", body: JSON.stringify({ title, body }) });
      setTitle(""); setBody(""); await loadNotifications();
    } catch (err) { setError(err instanceof Error ? err.message : "Create failed"); }
  }

  return (
    <div class="page account-page">
      <div class="tabs">
        <button class={tab === "account" ? "active" : ""} onClick={() => setTab("account")}>Account</button>
        <button class={tab === "notifications" ? "active" : ""} onClick={() => setTab("notifications")}>Notifications</button>
      </div>
      {error && <p class="error-text">{error}</p>}
      {message && <p class="notice success">{message}</p>}

      {tab === "account" && (
        <>
          <section class="panel">
            <header class="panel-head"><div><span class="eyebrow">Profile</span><h2>{user.username}</h2></div><span class="badge">{user.roles.join(", ")}</span></header>
            <div class="kv-grid">
              <div><span>User ID</span><strong>{user.user_id}</strong></div>
              <div><span>Public ID</span><strong>{user.public_id || "—"}</strong></div>
              <div><span>Roles</span><strong>{user.roles.join(", ")}</strong></div>
              <div><span>Session</span><strong>Cookie session</strong></div>
            </div>
          </section>

          <div class="grid two">
            <section class="panel">
              <header class="panel-head"><div><span class="eyebrow">Security</span><h2>Change password</h2></div></header>
              <form class="form" onSubmit={changePassword}>
                <label class="field"><span>Current password</span><input name="current_password" type="password" required /></label>
                <label class="field"><span>New password</span><input name="new_password" type="password" minLength={8} required /></label>
                <button class="btn primary" type="submit">Change password</button>
              </form>
              <div class="section-head"><h3>Sessions</h3></div>
              <button class="btn ghost danger" onClick={revokeSessions}><Icon name="logout" />Revoke all sessions</button>
            </section>

            <section class="panel">
              <header class="panel-head"><div><span class="eyebrow">Lifecycle</span><h2>Data and deletion</h2></div></header>
              <p class="muted">Export all account data as JSON, or permanently delete the account and its owned data.</p>
              <button class="btn ghost" onClick={exportAccount}><Icon name="send" />Export account data</button>
              <div class="section-head"><h3>Delete account</h3></div>
              <label class="field"><span>Type <code>{user.username}</code> to confirm</span>
                <input value={confirmDelete} onInput={(e) => setConfirmDelete((e.target as HTMLInputElement).value)} /></label>
              <button class="btn ghost danger" onClick={deleteAccount}>Delete account</button>
            </section>
          </div>
        </>
      )}

      {tab === "notifications" && (
        <>
          <section class="panel">
            <header class="panel-head"><div><span class="eyebrow">Inbox</span><h2>Notifications</h2></div>
              <button class="icon-btn" onClick={loadNotifications} aria-label="Refresh"><Icon name="refresh" /></button></header>
            <form class="form" onSubmit={createNotification}>
              <div class="form-row">
                <label class="field grow"><span>Title</span><input value={title} onInput={(e) => setTitle((e.target as HTMLInputElement).value)} required /></label>
                <label class="field grow"><span>Body</span><input value={body} onInput={(e) => setBody((e.target as HTMLInputElement).value)} required /></label>
              </div>
              <button class="btn ghost" type="submit" aria-label="Add"><Icon name="plus" />Create notification</button>
            </form>
            <div class="stack">
              {notifications.map((notification) => (
                <article class={`item-card ${notification.read ? "" : "active"}`} key={notification.notification_id}>
                  <div class="item-head"><strong>{notification.title}</strong>
                    <span class={`badge ${notification.read ? "" : "ok"}`}>{notification.read ? "read" : "unread"}</span>
                    <span class={`badge ${notification.delivered ? "ok" : ""}`}>{notification.delivered ? "delivered" : "local"}</span>
                  </div>
                  <p>{notification.body}</p>
                  <small>{notification.delivery_detail || "no delivery detail"}</small>
                  {!notification.read && <button class="btn ghost" onClick={() => markRead(notification.notification_id)}>Mark read</button>}
                </article>
              ))}
              {!notifications.length && <p class="empty">No notifications yet.</p>}
            </div>
          </section>
        </>
      )}
    </div>
  );
}
