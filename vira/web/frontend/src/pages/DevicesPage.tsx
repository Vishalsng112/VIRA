import { useEffect, useState } from "preact/hooks";
import { api } from "../api";
import { Icon } from "../components/Icon";

export function DevicesPage() {
  const [devices, setDevices] = useState<any[]>([]);
  const [selected, setSelected] = useState<any | null>(null);
  const [summary, setSummary] = useState<any | null>(null);
  const [error, setError] = useState("");

  async function load() {
    try {
      const data = await api<{ devices: any[] }>("/api/v1/devices?limit=100");
      setDevices(data.devices || []);
      if (!selected && data.devices?.length) select(data.devices[0]);
    } catch (err) { setError(err instanceof Error ? err.message : "Load failed"); }
  }
  async function select(device: any) {
    setSelected(device); setSummary(null);
    try {
      const report = await api<any>(`/api/v1/insights/v2/summary?device_id=${encodeURIComponent(device.device_id)}&days=7`);
      setSummary(report);
    } catch { setSummary(null); }
  }
  useEffect(() => { load(); }, []);

  return (
    <div class="two-col devices">
      <section class="panel">
        <header class="panel-head"><div><span class="eyebrow">Fleet</span><h2>Devices</h2></div><button class="icon-btn" onClick={load}><Icon name="refresh" /></button></header>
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
            {summary ? (
              <>
                <div class="kpis compact">
                  <div class="kpi"><span class="kpi-label">App time</span><strong class="kpi-value">{Math.round((summary.totals?.app_ms || 0) / 60000)}m</strong></div>
                  <div class="kpi"><span class="kpi-label">Screen</span><strong class="kpi-value">{Math.round((summary.totals?.screen_ms || 0) / 60000)}m</strong></div>
                  <div class="kpi"><span class="kpi-label">Focus</span><strong class="kpi-value">{summary.focus?.score || 0}%</strong></div>
                  <div class="kpi"><span class="kpi-label">Unlocks</span><strong class="kpi-value">{summary.totals?.unlocks || 0}</strong></div>
                </div>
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
