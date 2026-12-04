import { useState } from "preact/hooks";
import { api, ApiError } from "../api";
import { navigate } from "../router";

type Mode = "login" | "setup" | "forgot";

export function AuthPage({ mode }: { mode: Mode }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [recovery, setRecovery] = useState("");

  async function submit(event: Event, kind: Mode) {
    event.preventDefault();
    const form = event.currentTarget as HTMLFormElement;
    const data = Object.fromEntries(new FormData(form).entries());
    setBusy(true); setError("");
    try {
      if (kind === "login") {
        await api("/api/v1/auth/login", { method: "POST", body: JSON.stringify(data) });
        navigate("/app/chat");
      } else if (kind === "setup") {
        const result = await api<any>("/api/v1/auth/setup", { method: "POST", body: JSON.stringify(data) });
        setRecovery(result.recovery_code || "");
      } else {
        await api("/api/v1/auth/password/reset", { method: "POST", body: JSON.stringify(data) });
        setRecovery("Password updated. You can sign in now.");
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Request failed");
    } finally {
      setBusy(false);
    }
  }

  const title = mode === "setup" ? "Set up VIRA" : mode === "forgot" ? "Reset password" : "Welcome back";
  const subtitle = mode === "setup"
    ? "Create the administrator account for this server."
    : mode === "forgot" ? "Use your recovery code to choose a new password."
      : "Sign in to your local VIRA console.";

  return (
    <div class="auth-shell">
      <div class="auth-aside">
        <div class="brand large"><span class="brand-mark">V</span><span><strong>VIRA</strong><small>Private, local-first AI</small></span></div>
        <h2>Your agents, data and tools stay on your hardware.</h2>
        <p>One workspace for chat, memory, knowledge, automations and the server control plane.</p>
        <ul>
          <li><span>01</span> Chat with tool-using agents</li>
          <li><span>02</span> Inspect every run and approval</li>
          <li><span>03</span> Operate your own server</li>
        </ul>
      </div>
      <div class="auth-card">
        <div class="auth-head"><span class="eyebrow">VIRA Console</span><h1>{title}</h1><p>{subtitle}</p></div>
        {recovery ? (
          <div class="notice success">
            <strong>{recovery.includes("Password") ? "Done" : "Save your recovery code"}</strong>
            <pre>{recovery}</pre>
            <button class="btn primary" onClick={() => navigate("/login")}>Continue to sign in</button>
          </div>
        ) : (
          <form class="form" onSubmit={(event) => submit(event, mode)}>
            <label class="field"><span>Username</span><input name="username" autoComplete="username" required /></label>
            {mode === "forgot" && <label class="field"><span>Recovery code</span><input name="recovery_code" required /></label>}
            <label class="field"><span>{mode === "forgot" ? "New password" : "Password"}</span><input name="password" type="password" autoComplete={mode === "login" ? "current-password" : "new-password"} required /></label>
            {mode !== "login" && <label class="field"><span>Confirm password</span><input name="confirm_password" type="password" required /></label>}
            {error && <p class="error-text">{error}</p>}
            <button type="submit" class="btn primary wide" disabled={busy}>{busy ? "Working…" : mode === "setup" ? "Create admin" : mode === "forgot" ? "Reset password" : "Sign in"}</button>
          </form>
        )}
        <div class="auth-links">
          {mode === "login" && <><a href="/forgot" onClick={(e) => { e.preventDefault(); navigate("/forgot"); }}>Forgot password</a><span>·</span><a href="/setup" onClick={(e) => { e.preventDefault(); navigate("/setup"); }}>First-run setup</a></>}
          {mode !== "login" && <a href="/login" onClick={(e) => { e.preventDefault(); navigate("/login"); }}>Back to sign in</a>}
        </div>
      </div>
    </div>
  );
}
