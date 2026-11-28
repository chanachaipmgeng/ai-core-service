import { CORE_PROCESSES } from "../services/catalog";
import { useSettings } from "../state/SettingsContext";

export function SettingsPanel() {
  const { settings, update } = useSettings();

  return (
    <>
      <h1>Settings</h1>
      <p className="sub">
        Base URLs and API key for the Ops Console. Stored in localStorage. Enable proxy to use Vite
        `/proxy/*` paths during local `npm run dev`.
      </p>
      <div className="card" style={{ maxWidth: 640 }}>
        <div className="field">
          <label htmlFor="apiKey">X-API-Key</label>
          <input
            id="apiKey"
            value={settings.apiKey}
            onChange={(e) => update({ apiKey: e.target.value })}
            autoComplete="off"
          />
        </div>
        <div className="field">
          <label>
            <input
              type="checkbox"
              checked={settings.useProxy}
              onChange={(e) => update({ useProxy: e.target.checked })}
            />{" "}
            Use Vite dev proxy (`/proxy/gateway` …)
          </label>
        </div>
        {CORE_PROCESSES.map((p) => (
          <div className="field" key={p.id}>
            <label htmlFor={`url-${p.id}`}>
              {p.name} URL (port {p.defaultPort})
            </label>
            <input
              id={`url-${p.id}`}
              value={settings.urls[p.id]}
              disabled={settings.useProxy}
              onChange={(e) =>
                update({ urls: { ...settings.urls, [p.id]: e.target.value } })
              }
            />
          </div>
        ))}
      </div>
    </>
  );
}
