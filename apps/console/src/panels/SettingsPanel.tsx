import { KeyRound, Network, RotateCcw } from "lucide-react";
import { PageHeader } from "../components/PageHeader";
import { ServingConfig } from "../components/ServingConfig";
import { BentoCard, BentoGrid } from "../components/bento";
import { CORE_PROCESSES } from "../services/catalog";
import { useSettings } from "../state/SettingsContext";

export function SettingsPanel() {
  const { settings, setSettings, reset } = useSettings();

  return (
    <>
      <PageHeader
        eyebrow="CONSOLE CONFIGURATION"
        tone="slate"
        title="Settings"
        subtitle="Configure the same knobs products use: X-API-Key and AI_CORE_* base URLs. Management BFF consolidates them behind one origin."
        actions={
          <button className="btn secondary" type="button" onClick={reset}>
            <RotateCcw size={14} aria-hidden="true" />
            <span>Reset defaults</span>
          </button>
        }
      />

      <BentoGrid>
        <BentoCard
          colSpan="col-span-12 lg:col-span-6"
          tone="cyan"
          title="Auth & routing"
          subtitle="Runtime key stays in sessionStorage only — never baked into the bundle"
          badge={settings.apiKey ? "key active" : "key unset"}
          badgeTone={settings.apiKey ? "emerald" : "amber"}
          icon={<KeyRound size={17} />}
        >
          <div className="field">
            <label htmlFor="apiKey">X-API-Key</label>
            <input
              id="apiKey"
              type="password"
              autoComplete="off"
              spellCheck={false}
              placeholder="paste a key for this tab"
              value={settings.apiKey}
              onChange={(e) => setSettings({ ...settings, apiKey: e.target.value })}
            />
            <p className="hint" style={{ marginTop: "0.35rem" }}>
              Kept in this tab only (sessionStorage) and cleared when the tab closes. The console
              image holds no key. Use an issued project key for labs and <code>/v1/core/*</code>;
              the Projects, Keys, Usage, Audit, Datasets and status pages need a{" "}
              <code>CORE_API_KEYS</code> service key.
            </p>
          </div>
          <label className="toggle">
            <input
              type="checkbox"
              checked={settings.useMgmt}
              onChange={(e) => setSettings({ ...settings, useMgmt: e.target.checked })}
            />
            {"Use management BFF (/v1/core/<process> + /v1/mgmt/status)"}
          </label>
          <div className="field" style={{ marginTop: "0.85rem" }}>
            <label htmlFor="mgmtUrl">Management URL (:8093)</label>
            <input
              id="mgmtUrl"
              value={settings.mgmtUrl}
              disabled={!settings.useMgmt}
              onChange={(e) => setSettings({ ...settings, mgmtUrl: e.target.value })}
              placeholder="empty = same origin"
            />
          </div>
          <label className="toggle" style={{ marginTop: "0.5rem" }}>
            <input
              type="checkbox"
              checked={settings.useProxy}
              disabled={settings.useMgmt}
              onChange={(e) => setSettings({ ...settings, useProxy: e.target.checked })}
            />
            Legacy Vite `/proxy/*` (only when mgmt is off)
          </label>
          <p className="hint" style={{ marginTop: "0.85rem" }}>
            Product repos keep local engines and opt in with <code>AI_CORE_FACE_URL</code> etc. This
            console exercises the shared core the same way — never deletes product locals.
          </p>
        </BentoCard>

        <BentoCard
          colSpan="col-span-12 lg:col-span-6"
          tone="sky"
          title="Direct process URLs"
          subtitle="Active only when Management BFF and Vite proxy are turned off"
          icon={<Network size={17} />}
        >
          {CORE_PROCESSES.map((p) => (
            <div className="field" key={p.id}>
              <label htmlFor={`url-${p.id}`}>
                {p.name} ({p.productEnvHint})
              </label>
              <input
                id={`url-${p.id}`}
                value={settings.urls[p.id]}
                disabled={settings.useMgmt || settings.useProxy}
                onChange={(e) =>
                  setSettings({
                    ...settings,
                    urls: { ...settings.urls, [p.id]: e.target.value },
                  })
                }
              />
            </div>
          ))}
        </BentoCard>

        <div className="col-span-12">
          <ServingConfig />
        </div>
      </BentoGrid>
    </>
  );
}
