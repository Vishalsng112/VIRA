import { useEffect, useState } from "preact/hooks";
import { api } from "../api";
import { Icon } from "../components/Icon";

export function DevicesPage() {
  const [devices, setDevices] = useState<any[]>([]);
  const [selected, setSelected] = useState<any | null>(null);
  const [summary, setSummary] = useState<any | null>(null);
  const [consents, setConsents] = useState<any[]>([]);
  const [commands, setCommands] = useState<any[]>([]);
  const [trend, setTrend] = useState<any[]>([]);
  const [consentType, setConsentType] = useState("screen_time");
  const [commandType, setCommandType] = useState("sync");
  const [pushToken, setPushToken] = useState("");
  const [pushTitle, setPushTitle] = useState("VIRA notification");
  const [pushBody, setPushBody] = useState("Hello from the console");
  const [grants, setGrants] = useState<any[]>([]);
  const [accessProviders, setAccessProviders] = useState<any[]>([]);
  const [pairing, setPairing] = useState<any>(null);
  const [pairingName, setPairingName] = useState("New device");
  const [claimCode, setClaimCode] = useState("");
  const [claimName, setClaimName] = useState("Paired device");
  const [claimPlatform, setClaimPlatform] = useState("android");
  const [grantUserId, setGrantUserId] = useState("");
  const [grantRole, setGrantRole] = useState("view");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  async function load() {
    try {
      const [data, providers] = await Promise.all([
        api<{ devices: any[] }>("/api/v1/devices?limit=100"),
        api<any[]>("/api/v1/devices/access").catch(() => []),
      ]);
      setDevices(data.devices || []);
      setAccessProviders(providers || []);
      if (!selected && data.devices?.length) select(data.devices[0]);
    } catch (err) { setError(err instanceof Error ? err.message : "Load failed"); }
  }
  async function select(device: any) {
    setSelected(device); setSummary(null);
    try {
      const [report, consentData, commandData, trendData, grantData] = await Promise.allSettled([
        api<any>(`/api/v1/insights/v2/summary?device_id=${encodeURIComponent(device.device_id)}&days=7`),
        api<any[]>(`/api/v1/devices/${encodeURIComponent(device.device_id)}/consent`),
        api<any[]>(`/api/v1/devices/${encodeURIComponent(device.device_id)}/commands`),
        api<any[]>(`/api/v1/devices/${encodeURIComponent(device.device_id)}/trend?days=7`),
        api<any[]>(`/api/v1/devices/${encodeURIComponent(device.device_id)}/access`),
      ]);
      setSummary(report.status === "fulfilled" ? report.value : null);
      setConsents(consentData.status === "fulfilled" ? consentData.value : []);
      setCommands(commandData.status === "fulfilled" ? commandData.value : []);
      setTrend(trendData.status === "fulfilled" ? trendData.value : []);
      setGrants(grantData.status === "fulfilled" ? grantData.value : []);
    } catch { setSummary(null); }
  }
  async function toggleConsent() {
    if (!selected) return;
    try {
      await api(`/api/v1/devices/${encodeURIComponent(selected.device_id)}/consent`, {
        method: "POST", body: JSON.stringify({ event_type: consentType, granted: true }),
      });
      setMessage("Consent enabled."); await select(selected);
    } catch (err) { setError(err instanceof Error ? err.message : "Consent failed"); }
  }
  async function sendCommand() {
    if (!selected) return;
    try {
      await api(`/api/v1/devices/${encodeURIComponent(selected.device_id)}/commands`, {
        method: "POST", body: JSON.stringify({ command_type: commandType, payload: {} }),
      });
      setMessage("Command queued."); await select(selected);
    } catch (err) { setError(err instanceof Error ? err.message : "Command failed"); }
  }
  async function registerPush() {
    if (!selected || !pushToken.trim()) return;
    try {
      await api(`/api/v1/devices/${encodeURIComponent(selected.device_id)}/push-tokens`, {
        method: "POST", body: JSON.stringify({ token: pushToken.trim(), provider: "fcm" }),
      });
      setPushToken(""); setMessage("Push token registered.");
    } catch (err) { setError(err instanceof Error ? err.message : "Push token failed"); }
  }
  async function sendPush() {
    if (!selected) return;
    try {
      const delivery = await api<any>(`/api/v1/devices/${encodeURIComponent(selected.device_id)}/push`, {
        method: "POST", body: JSON.stringify({ title: pushTitle, body: pushBody }),
      });
      setMessage(`Push: ${delivery.status}`);
    } catch (err) { setError(err instanceof Error ? err.message : "Push failed"); }
  }
  async function refreshInsight() {
    if (!selected) return;
    const day = new Date().toISOString().slice(0, 10);
    try {
      await api(`/api/v1/devices/${encodeURIComponent(selected.device_id)}/insights/refresh`, {
        method: "POST", body: JSON.stringify({ day }),
      });
      await select(selected);
    } catch (err) { setError(err instanceof Error ? err.message : "Refresh failed"); }
  }
  async function createPairing() {
    try {
      const data = await api<any>("/api/v1/devices/pairing", {
        method: "POST", body: JSON.stringify({ device_name: pairingName }),
      });
      setPairing(data); setClaimCode(data.code || ""); setMessage("Pairing code created.");
    } catch (err) { setError(err instanceof Error ? err.message : "Pairing failed"); }
  }
  async function cancelPairing() {
    if (!pairing) return;
    try {
      await api(`/api/v1/devices/pairing/${encodeURIComponent(pairing.pairing_id)}`, { method: "DELETE" });
      setPairing(null); setMessage("Pairing cancelled.");
    } catch (err) { setError(err instanceof Error ? err.message : "Cancel failed"); }
  }
  async function claimPairing(event: Event) {
    event.preventDefault();
    try {
      const result = await api<any>("/api/v1/devices/pairing/claim", {
        method: "POST",
        body: JSON.stringify({ code: claimCode, name: claimName, platform: claimPlatform }),
      });
      setPairing(null); setClaimCode(""); setMessage(`Paired ${result.device?.name || claimName}.`);
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "Claim failed"); }
  }
  async function addGrant(event: Event) {
    event.preventDefault();
    if (!selected || !grantUserId) return;
    try {
      await api(`/api/v1/devices/${encodeURIComponent(selected.device_id)}/access`, {
        method: "POST", body: JSON.stringify({ grantee_user_id: Number(grantUserId), role: grantRole }),
      });
      setGrantUserId(""); setMessage("Device grant added."); await select(selected);
    } catch (err) { setError(err instanceof Error ? err.message : "Grant failed"); }
  }
  async function revokeGrant(grant: any) {
    if (!selected || !confirm(`Revoke ${grant.role} access for user ${grant.grantee_user_id}?`)) return;
    try {
      await api(`/api/v1/devices/${encodeURIComponent(selected.device_id)}/access/${encodeURIComponent(grant.grant_id)}`, { method: "DELETE" });
      setMessage("Grant revoked."); await select(selected);
    } catch (err) { setError(err instanceof Error ? err.message : "Revoke failed"); }
  }
  async function revokeDevice() {
    if (!selected || !confirm(`Revoke device ${selected.display_name}?`)) return;
    try {
      await api(`/api/v1/devices/${encodeURIComponent(selected.device_id)}`, { method: "DELETE" });
      setSelected(null); setGrants([]); setMessage("Device revoked."); await load();
    } catch (err) { setError(err instanceof Error ? err.message : "Revoke failed"); }
  }
  useEffect(() => { load(); }, []);

  return (
    <div class="two-col devices">
      <section class="panel">
        <header class="panel-head"><div><span class="eyebrow">Fleet</span><h2>Devices</h2></div><button class="icon-btn" onClick={load} aria-label="Refresh"><Icon name="refresh" /></button></header>
        {error && <p class="error-text">{error}</p>}
        <div class="stack">
          {devices.map((device) => (
            <button key={device.device_id} class={`list-card ${selected?.device_id === device.device_id ? "active" : ""}`} onClick={() => select(device)}>
              <span class={`dot ${device.status}`} />
              <span class="grow"><strong>{device.display_name}</strong><small>{device.platform} · {device.device_type} · {device.access_role || "—"}</small></span>
              <span class="badge">{device.status}</span>
            </button>
          ))}
          {!devices.length && <p class="empty">No devices registered.</p>}
        </div>
        <div class="section-head"><h3>Pair a device</h3></div>
        <div class="inline-form">
          <input value={pairingName} onInput={(e) => setPairingName((e.target as HTMLInputElement).value)} placeholder="Device name" />
          <button class="btn ghost" onClick={createPairing} aria-label="Add"><Icon name="plus" />Create code</button>
        </div>
        {pairing && (
          <article class="item-card">
            <div class="item-head"><strong>{pairing.code}</strong><span class="badge">expires {new Date(pairing.expires_at).toLocaleTimeString()}</span></div>
            {pairing.qr_payload && <img class="pairing-qr" src={pairing.qr_payload} alt="Device pairing QR code" />}
            <button class="btn ghost danger" onClick={cancelPairing}>Cancel pairing</button>
          </article>
        )}
        <form class="form" onSubmit={claimPairing}>
          <div class="form-row">
            <label class="field grow"><span>Claim code</span><input value={claimCode} onInput={(e) => setClaimCode((e.target as HTMLInputElement).value)} required /></label>
            <label class="field grow"><span>Name</span><input value={claimName} onInput={(e) => setClaimName((e.target as HTMLInputElement).value)} required /></label>
            <label class="field"><span>Platform</span><select value={claimPlatform} onChange={(e) => setClaimPlatform((e.target as HTMLSelectElement).value)}><option value="android">android</option><option value="ios">ios</option><option value="linux">linux</option><option value="macos">macos</option><option value="windows">windows</option></select></label>
          </div>
          <button class="btn ghost" type="submit">Claim pairing</button>
        </form>
        <div class="section-head"><h3>Access providers</h3></div>
        <div class="stack">{accessProviders.map((provider) => (
          <div class="kv" key={provider.provider}><span>{provider.provider}</span><span class={`badge ${provider.available ? "ok" : "bad"}`}>{provider.available ? provider.url : provider.detail}</span></div>
        ))}</div>
      </section>
      <section class="panel">
        {selected ? (
          <>
            <header class="panel-head"><div><span class="eyebrow">Device</span><h2>{selected.display_name}</h2></div><span class="badge">{selected.status}</span></header>
            <div class="kv-grid">
              <div><span>Platform</span><strong>{selected.platform} {selected.os_version || ""}</strong></div>
              <div><span>Type</span><strong>{selected.device_type}</strong></div>
              <div><span>Last seen</span><strong>{selected.last_seen_at ? new Date(selected.last_seen_at).toLocaleString() : "Never"}</strong></div>
              <div><span>Client</span><strong>{selected.client_version || "—"}</strong></div>
            </div>
            {message && <p class="success-text">{message}</p>}
            {error && <p class="error-text">{error}</p>}
            <div class="toolbar wrap">
              <select value={consentType} onChange={(e) => setConsentType((e.target as HTMLSelectElement).value)}>
                <option value="screen_time">screen_time</option><option value="activity">activity</option>
                <option value="location">location</option><option value="heartbeat">heartbeat</option>
              </select>
              <button class="btn ghost" onClick={toggleConsent}>Grant consent</button>
              <select value={commandType} onChange={(e) => setCommandType((e.target as HTMLSelectElement).value)}>
                <option value="sync">sync</option><option value="refresh">refresh</option><option value="ping">ping</option>
              </select>
              <button class="btn ghost" onClick={sendCommand}>Queue command</button>
              <button class="btn ghost" onClick={refreshInsight}>Refresh insight</button>
            </div>
            <div class="section-head"><h3>Device access</h3><span>{grants.length}</span></div>
            <form class="inline-form" onSubmit={addGrant}>
              <input placeholder="User ID" value={grantUserId} onInput={(e) => setGrantUserId((e.target as HTMLInputElement).value)} />
              <select value={grantRole} onChange={(e) => setGrantRole((e.target as HTMLSelectElement).value)}>
                <option value="view">view</option><option value="control">control</option>
              </select>
              <button class="btn ghost" type="submit">Add access</button>
            </form>
            <div class="stack">{grants.map((grant) => (
              <div class="kv" key={grant.grant_id}><span>User {grant.grantee_user_id}</span><span class="badge">{grant.role}</span>
                <button class="icon-btn tiny" onClick={() => revokeGrant(grant)}><Icon name="trash" size={14} /></button></div>
            ))}</div>
            <div class="toolbar"><button class="btn ghost danger" onClick={revokeDevice}>Revoke device</button></div>
            <div class="section-head"><h3>Push</h3></div>
            <form class="inline-form" onSubmit={(e) => { e.preventDefault(); registerPush(); }}>
              <input placeholder="FCM push token" value={pushToken} onInput={(e) => setPushToken((e.target as HTMLInputElement).value)} />
              <button class="btn ghost" type="submit">Register token</button>
            </form>
            <div class="inline-form">
              <input value={pushTitle} onInput={(e) => setPushTitle((e.target as HTMLInputElement).value)} />
              <input value={pushBody} onInput={(e) => setPushBody((e.target as HTMLInputElement).value)} />
              <button class="btn ghost" onClick={sendPush}>Send test push</button>
            </div>
            {summary ? (
              <>
                <div class="kpis compact">
                  <div class="kpi"><span class="kpi-label">App time</span><strong class="kpi-value">{Math.round((summary.totals?.app_ms || 0) / 60000)}m</strong></div>
                  <div class="kpi"><span class="kpi-label">Screen</span><strong class="kpi-value">{Math.round((summary.totals?.screen_ms || 0) / 60000)}m</strong></div>
                  <div class="kpi"><span class="kpi-label">Focus</span><strong class="kpi-value">{summary.focus?.score || 0}%</strong></div>
                  <div class="kpi"><span class="kpi-label">Unlocks</span><strong class="kpi-value">{summary.totals?.unlocks || 0}</strong></div>
                </div>
                <div class="section-head"><h3>Trend</h3><span>{trend.length} days</span></div>
                <div class="table-wrap"><table>
                  <thead><tr><th>Day</th><th>Focus</th><th>Screen</th><th>Events</th></tr></thead>
                  <tbody>{trend.map((item) => (
                    <tr key={item.day}><td>{item.day}</td><td>{item.focus_minutes}m</td><td>{item.screen_minutes}m</td><td>{item.event_count}</td></tr>
                  ))}</tbody>
                </table></div>
                <div class="section-head"><h3>Consent</h3><span>{consents.length}</span></div>
                <div class="stack">{consents.map((consent) => (
                  <div class="kv" key={consent.event_type}><span>{consent.event_type}</span><span class={`badge ${consent.granted ? "ok" : "bad"}`}>{consent.granted ? "granted" : "denied"}</span></div>
                ))}</div>
                <div class="section-head"><h3>Commands</h3><span>{commands.length}</span></div>
                <div class="stack">{commands.map((command) => (
                  <div class="kv" key={command.command_id}><span>{command.command_type}</span><span class="badge">{command.status}</span></div>
                ))}</div>
                <div class="section-head"><h3>Recommendations</h3><span>{summary.recommendations?.length || 0}</span></div>
                <div class="stack">
                  {(summary.recommendations || []).map((item: any) => (
                    <article class="item-card" key={item.id}><div class="item-head"><strong>{item.title}</strong><span class={`badge ${item.severity === "warning" ? "bad" : ""}`}>{item.severity}</span></div>
                      <p>{item.detail}</p></article>
                  ))}
                  {!(summary.recommendations || []).length && <p class="empty">No recommendations for this period.</p>}
                </div>
              </>
            ) : <p class="empty">No insight summary available for this device.</p>}
          </>
        ) : <p class="empty">Select a device.</p>}
      </section>
    </div>
  );
}
