import { useCallback, useEffect, useMemo, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { Cpu, KeyRound, Menu, Moon, Search, Sun, X } from "lucide-react";
import { explain, mgmtJson, type ProjectRow } from "../services/ops";
import { useSettings } from "../state/SettingsContext";
import { useTheme } from "../state/ThemeContext";
import { ActiveProjectProvider } from "./ActiveProject";
import { CommandPalette } from "./CommandPalette";
import {
  directoryView,
  projectLabel,
  type DirectoryProject,
  type DirectoryView,
} from "./directory";
import { GROUP_META, panelIcon } from "./icons";
import { SHELL_NAV, TRITON_SHELL_STATUS, shellPath } from "./nav";
import { SHELL_PROJECT_HINT } from "./panelProject";

const PREFERRED_PROJECT_KEY = "ai-core-console-active-project";

function readPreferred(): string {
  try {
    return sessionStorage.getItem(PREFERRED_PROJECT_KEY) ?? "";
  } catch {
    return "";
  }
}

function writePreferred(id: string): void {
  try {
    sessionStorage.setItem(PREFERRED_PROJECT_KEY, id);
  } catch {
    /* session storage can be blocked; the select still works for this view */
  }
}

function toDirectory(row: ProjectRow): DirectoryProject {
  return { projectId: row.projectId, name: row.name || "", source: row.source };
}

function groupForPathname(pathname: string): string {
  for (const group of SHELL_NAV) {
    for (const item of group.items) {
      const target = shellPath(item.id);
      if (target === "/" ? pathname === "/" : pathname === target || pathname.startsWith(`${target}/`)) {
        return group.id;
      }
    }
  }
  return "console";
}

/**
 * VaultX Obsidian Glass Dual-Rail Shell.
 * Keeps all catalog routes, nav labels, #shell-project, and data-directory contracts intact.
 */
export function OpsShell() {
  const { settings } = useSettings();
  const { isDark, toggleTheme } = useTheme();
  const location = useLocation();
  const navigate = useNavigate();
  const [menuOpen, setMenuOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [phase, setPhase] = useState<"loading" | "error" | "ready">("loading");
  const [projects, setProjects] = useState<DirectoryProject[]>([]);
  const [message, setMessage] = useState("");
  const [preferredId, setPreferredId] = useState(readPreferred);

  const routeGroupId = useMemo(() => groupForPathname(location.pathname), [location.pathname]);
  const [selectedGroupId, setSelectedGroupId] = useState<string>(routeGroupId);

  useEffect(() => {
    setSelectedGroupId(routeGroupId);
  }, [routeGroupId]);

  const load = useCallback(async () => {
    setPhase("loading");
    setMessage("");
    try {
      const body = await mgmtJson<{ items?: ProjectRow[] }>(settings, "/v1/mgmt/projects");
      setProjects((body.items || []).map(toDirectory));
      setPhase("ready");
    } catch (error) {
      setProjects([]);
      setMessage(explain(error));
      setPhase("error");
    }
  }, [settings]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    setMenuOpen(false);
  }, [location.pathname]);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPaletteOpen((open) => !open);
        return;
      }
      if (event.key === "Escape" && menuOpen) {
        setMenuOpen(false);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [menuOpen]);

  const view = directoryView(phase, projects, message, preferredId);
  const activeProjectId = view.status === "ready" ? view.selectedId : "";
  const mode = settings.useMgmt ? "mgmt BFF" : settings.useProxy ? "vite proxy" : "direct";
  const key = settings.apiKey ? `${settings.apiKey.slice(0, 6)}…` : "unset";
  const activeGroup = SHELL_NAV.find((g) => g.id === selectedGroupId) ?? SHELL_NAV[0];
  const activeGroupMeta = GROUP_META[activeGroup.id] ?? GROUP_META.console;

  function chooseProject(id: string) {
    setPreferredId(id);
    writePreferred(id);
  }

  function selectModule(groupId: string) {
    setSelectedGroupId(groupId);
    const group = SHELL_NAV.find((g) => g.id === groupId);
    if (!group || group.items.length === 0) return;
    const alreadyInside = group.items.some((it) => {
      const p = shellPath(it.id);
      return p === "/" ? location.pathname === "/" : location.pathname.startsWith(p);
    });
    if (!alreadyInside) {
      const preferred = group.items.find((it) => it.id === "overview") ?? group.items[0];
      navigate(shellPath(preferred.id));
    }
  }

  return (
    <ActiveProjectProvider projectId={activeProjectId}>
      <div className="shell-root flex min-h-screen font-sans text-ink antialiased">
        <a
          href="#console-main"
          className="sr-only !text-accent focus:not-sr-only focus:absolute focus:left-3 focus:top-3 focus:z-50 focus:rounded-xl focus:bg-panel focus:px-3 focus:py-2 focus:shadow-sm"
        >
          Skip to screen
        </a>

        {/* Two-Column Dual-Rail Sidebar (Desktop >= 1024px) */}
        <aside className="sv-dual-sidebar hidden lg:flex" aria-label="Primary navigation">
          {/* Column 1: Module Rail */}
          <div className="sv-dual-rail">
            <div className="flex flex-col items-center gap-4 w-full">
              <NavLink to="/" className="sv-rail-brand" title="AI Core Ops Console">
                <Cpu size={19} />
              </NavLink>
              <div className="sv-rail-groups">
                {SHELL_NAV.map((group) => {
                  const meta = GROUP_META[group.id] ?? GROUP_META.console;
                  const isActive = group.id === activeGroup.id;
                  return (
                    <button
                      key={group.id}
                      type="button"
                      className={`sv-rail-btn ${isActive ? "is-active" : ""}`}
                      data-tone={meta.tone}
                      title={`${group.label} — ${meta.description}`}
                      aria-current={isActive ? "true" : undefined}
                      onClick={() => selectModule(group.id)}
                    >
                      {meta.icon(18)}
                      <span className="sv-rail-btn__label">{meta.shortLabel}</span>
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="sv-rail-footer">
              <button
                type="button"
                className="sv-icon-btn"
                onClick={() => setPaletteOpen(true)}
                title="Command palette (Ctrl+K)"
                aria-label="Open command palette"
              >
                <Search size={15} />
              </button>
              <button
                type="button"
                className="sv-icon-btn"
                onClick={toggleTheme}
                title={isDark ? "Switch to light mode" : "Switch to dark Obsidian mode"}
                aria-label={isDark ? "Switch to light mode" : "Switch to dark mode"}
              >
                {isDark ? <Sun size={15} /> : <Moon size={15} />}
              </button>
            </div>
          </div>

          {/* Column 2: Sub-Screens Panel */}
          <div className="sv-sub-panel">
            <div className="sv-sub-panel__head">
              <div className="sv-sub-panel__brand">
                <span className="sv-sub-panel__title">AI Core</span>
                <span className="font-mono text-[10px] text-muted">OPS</span>
              </div>
              <div className="sv-sub-panel__group">{activeGroup.label}</div>
              <p className="sv-sub-panel__desc">{activeGroupMeta.description}</p>
            </div>

            <nav aria-label="Console" className="shell-nav flex-1 overflow-y-auto px-2.5 py-3">
              <div className="flex flex-col gap-1">
                {activeGroup.items.map((item) => (
                  <NavLink
                    key={item.id}
                    to={shellPath(item.id)}
                    end={item.id === "overview"}
                    className={({ isActive }) => (isActive ? "is-active" : "")}
                  >
                    <span className="shrink-0 opacity-85" aria-hidden="true">
                      {panelIcon(item.id, 15)}
                    </span>
                    <span className="truncate">{item.label}</span>
                  </NavLink>
                ))}
              </div>
            </nav>

            <div className="sv-sub-panel__footer">
              <div className="flex items-center justify-between text-[11px] font-mono text-muted">
                <span>{mode}</span>
                <span>{settings.apiKey ? `key ${key}` : "no key"}</span>
              </div>
              <TritonMark />
            </div>
          </div>
        </aside>

        {/* Right Main Content Column */}
        <div className="flex min-w-0 flex-1 flex-col">
          <header className="sv-topbar">
            <div className="flex items-center justify-between gap-3 px-3 py-2 lg:hidden">
              <div className="flex items-center gap-2.5 min-w-0">
                <button
                  type="button"
                  className="sv-header-chip"
                  aria-expanded={menuOpen}
                  aria-controls="shell-menu"
                  onClick={() => setMenuOpen((open) => !open)}
                >
                  <Menu size={15} />
                  <span>Menu</span>
                </button>
                <span className="text-sm font-semibold tracking-tight text-ink truncate">AI Core</span>
              </div>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  className="sv-icon-btn"
                  onClick={() => setPaletteOpen(true)}
                  aria-label="Open command palette"
                >
                  <Search size={14} />
                </button>
                <button
                  type="button"
                  className="sv-icon-btn"
                  onClick={toggleTheme}
                  aria-label={isDark ? "Switch to light mode" : "Switch to dark mode"}
                >
                  {isDark ? <Sun size={14} /> : <Moon size={14} />}
                </button>
              </div>
            </div>

            <div className="flex flex-col gap-2.5 px-3 py-2.5 sm:flex-row sm:items-center sm:justify-between sm:px-5 lg:px-6">
              <ProjectSwitcher view={view} onSelect={chooseProject} onRetry={() => void load()} />

              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  className="sv-header-chip hidden sm:inline-flex"
                  onClick={() => setPaletteOpen(true)}
                >
                  <Search size={13} />
                  <span>Quick jump</span>
                  <kbd>Ctrl K</kbd>
                </button>

                <NavLink
                  to={shellPath("settings")}
                  className="sv-header-chip"
                  title="Configure X-API-Key and routing"
                >
                  <KeyRound size={13} className={settings.apiKey ? "text-emerald-400" : "text-amber-400"} />
                  <span className="font-mono text-[11px]">
                    {mode} · {settings.apiKey ? key : "set key"}
                  </span>
                </NavLink>

                <div className="hidden xl:inline-flex">
                  <TritonMark />
                </div>

                <button
                  type="button"
                  className="sv-header-chip hidden lg:inline-flex"
                  onClick={toggleTheme}
                  aria-label={isDark ? "Switch to light mode" : "Switch to dark mode"}
                  title={isDark ? "Light mode" : "Obsidian dark mode"}
                >
                  {isDark ? <Sun size={13} /> : <Moon size={13} />}
                  <span>{isDark ? "Light" : "Dark"}</span>
                </button>
              </div>
            </div>
          </header>

          {/* Mobile Drawer */}
          {menuOpen ? (
            <div className="fixed inset-0 z-40 lg:hidden">
              <button
                type="button"
                className="shell-scrim absolute inset-0 bg-black/60 backdrop-blur-sm"
                aria-label="Close menu"
                onClick={() => setMenuOpen(false)}
              />
              <div
                id="shell-menu"
                className="shell-menu absolute inset-y-0 left-0 flex w-[min(100%,290px)] flex-col border-r border-line bg-panel shadow-2xl"
              >
                <div className="flex items-center justify-between border-b border-line px-4 py-3">
                  <div className="flex items-center gap-2">
                    <span className="sv-rail-brand h-7 w-7 rounded-lg">
                      <Cpu size={14} />
                    </span>
                    <span className="text-sm font-semibold text-ink">AI Core · Ops</span>
                  </div>
                  <button
                    type="button"
                    className="sv-icon-btn"
                    onClick={() => setMenuOpen(false)}
                    aria-label="Close menu"
                  >
                    <X size={14} />
                  </button>
                </div>
                <nav aria-label="Console" className="shell-nav flex-1 overflow-y-auto px-3 pb-5">
                  {SHELL_NAV.map((group) => (
                    <div key={group.id} className="mt-4 first:mt-2">
                      <div className="px-2 pb-1 text-[10px] font-semibold uppercase tracking-[0.08em] text-muted">
                        {group.label}
                      </div>
                      <div className="flex flex-col gap-1">
                        {group.items.map((item) => (
                          <NavLink
                            key={item.id}
                            to={shellPath(item.id)}
                            end={item.id === "overview"}
                            className={({ isActive }) => (isActive ? "is-active" : "")}
                          >
                            <span className="shrink-0 opacity-85" aria-hidden="true">
                              {panelIcon(item.id, 15)}
                            </span>
                            <span>{item.label}</span>
                          </NavLink>
                        ))}
                      </div>
                    </div>
                  ))}
                </nav>
              </div>
            </div>
          ) : null}

          <main id="console-main" tabIndex={-1} className="min-w-0 flex-1 overflow-x-auto px-3 py-4 sm:px-5 lg:px-6">
            <div key={location.pathname} className="shell-panel">
              <Outlet />
            </div>
          </main>
        </div>
      </div>

      <CommandPalette
        open={paletteOpen}
        onClose={() => setPaletteOpen(false)}
        projects={projects}
        onSelectProject={chooseProject}
      />
    </ActiveProjectProvider>
  );
}

function TritonMark() {
  return (
    <span
      className="sv-header-chip cursor-default"
      title="Triton serving stays a stub. live stays false, and this console does not offer infer."
    >
      <span className="h-1.5 w-1.5 rounded-full border border-current" aria-hidden />
      <span>Triton · {TRITON_SHELL_STATUS}</span>
    </span>
  );
}

function ProjectSwitcher({
  view,
  onSelect,
  onRetry,
}: {
  view: DirectoryView;
  onSelect: (id: string) => void;
  onRetry: () => void;
}) {
  if (view.status === "loading") {
    return (
      <div className="shell-state min-w-0 flex-1" data-directory="loading">
        <div className="flex items-center gap-2">
          <span className="text-[10px] font-semibold uppercase tracking-[0.08em] text-muted">Project</span>
          <p role="status" className="m-0 text-[12px] text-muted">
            Loading projects…
          </p>
        </div>
      </div>
    );
  }

  if (view.status === "error") {
    return (
      <div className="shell-state min-w-0 flex-1" data-directory="error" role="alert">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[10px] font-semibold uppercase tracking-[0.08em] text-muted">Project</span>
          <span className="error text-xs">Projects did not load</span>
          <span className="font-mono text-[11px] text-muted truncate max-w-md">{view.message}</span>
          <button className="btn secondary !py-1 !px-2.5 !text-xs" type="button" onClick={onRetry}>
            Retry
          </button>
        </div>
      </div>
    );
  }

  if (view.status === "empty") {
    return (
      <div className="shell-state min-w-0 flex-1" data-directory="empty" role="status">
        <div className="flex items-center gap-2 text-[12px] text-ink">
          <span className="text-[10px] font-semibold uppercase tracking-[0.08em] text-muted">Project</span>
          <span>No projects yet.</span>
          <NavLink to="/projects" className="font-semibold !text-accent !underline">
            Open Projects / Keys
          </NavLink>
        </div>
      </div>
    );
  }

  return (
    <div className="shell-state min-w-0 flex-1" data-directory="ready">
      <div className="flex flex-wrap items-center gap-2.5">
        <label className="flex items-center gap-2 min-w-0" htmlFor="shell-project">
          <span className="text-[10px] font-semibold uppercase tracking-[0.08em] text-muted shrink-0">
            Project
          </span>
          <select
            id="shell-project"
            className="!w-auto min-w-[200px] max-w-xs !py-1.5 !text-xs"
            value={view.selectedId}
            onChange={(event) => onSelect(event.target.value)}
          >
            {view.projects.map((project) => (
              <option key={project.projectId} value={project.projectId}>
                {projectLabel(project)}
              </option>
            ))}
          </select>
        </label>
        <span className="hidden md:inline text-[11px] text-muted truncate">{SHELL_PROJECT_HINT}</span>
      </div>
    </div>
  );
}
