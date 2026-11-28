import { NavLink, Outlet } from "react-router-dom";
import { CONSOLE_PANELS } from "../services/catalog";

export function Layout() {
  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          AI Core Console
          <span>Ops smoke · OpenAPI consumer</span>
        </div>
        <nav className="nav">
          {CONSOLE_PANELS.map((p) => (
            <NavLink key={p.id} to={p.path} end={p.path === "/"}>
              {p.title}
            </NavLink>
          ))}
        </nav>
      </aside>
      <main className="main">
        <Outlet />
      </main>
    </div>
  );
}
