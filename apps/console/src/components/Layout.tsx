import { NavLink, Outlet } from "react-router-dom";
import { CONSOLE_PANELS } from "../services/catalog";
import { useSettings } from "../state/SettingsContext";

export function Layout() {
  const { settings } = useSettings();
  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">
            <span className="brand-orb" aria-hidden />
            AI Core
          </div>
          <span>Ops Console · same X-API-Key path as products</span>
        </div>
        <nav className="nav">
          {CONSOLE_PANELS.map((p) => (
            <NavLink key={p.id} to={p.path} end={p.path === "/"}>
              <span className="nav-dot" aria-hidden />
              {p.title}
            </NavLink>
          ))}
        </nav>
        <div className="sidebar-foot">
          Mode: <strong>{settings.useMgmt ? "mgmt BFF" : settings.useProxy ? "vite proxy" : "direct"}</strong>
          <br />
          Key: {settings.apiKey ? `${settings.apiKey.slice(0, 6)}…` : "unset"}
        </div>
      </aside>
      <main className="main">
        <Outlet />
      </main>
    </div>
  );
}
