import { useCallback, useEffect, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { explain, mgmtJson, type ProjectRow } from "../services/ops";
import { useSettings } from "../state/SettingsContext";
import { ActiveProjectProvider } from "./ActiveProject";
import {
  directoryView,
  projectLabel,
  type DirectoryProject,
  type DirectoryView,
} from "./directory";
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

/**
 * Shared screen template. Existing panels render in the outlet with their own logic.
 * The project control shows loading, empty, and error from GET /v1/mgmt/projects.
 */
export function OpsShell() {
  const { settings } = useSettings();
  const location = useLocation();
  const [menuOpen, setMenuOpen] = useState(false);
  const [phase, setPhase] = useState<"loading" | "error" | "ready">("loading");
  const [projects, setProjects] = useState<DirectoryProject[]>([]);
  const [message, setMessage] = useState("");
  const [preferredId, setPreferredId] = useState(readPreferred);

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
    if (!menuOpen) return;
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") setMenuOpen(false);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [menuOpen]);

  const view = directoryView(phase, projects, message, preferredId);
  const activeProjectId = view.status === "ready" ? view.selectedId : "";
  const mode = settings.useMgmt ? "mgmt BFF" : settings.useProxy ? "vite proxy" : "direct";
  const key = settings.apiKey ? `${settings.apiKey.slice(0, 6)}…` : "unset";

  function chooseProject(id: string) {
    setPreferredId(id);
    writePreferred(id);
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
      <aside className="sticky top-0 hidden h-screen w-[232px] shrink-0 flex-col border-r border-line bg-panel lg:flex">
        <Brand />
        <ShellNav />
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="border-b border-line bg-panel">
          <div className="flex items-center gap-3 px-3 py-2 lg:hidden">
            <button
              type="button"
              className="rounded-xl border border-line bg-panel px-2.5 py-1 text-[13px] font-medium text-ink"
              aria-expanded={menuOpen}
              aria-controls="shell-menu"
              onClick={() => setMenuOpen((open) => !open)}
            >
              Menu
            </button>
            <Brand compact />
          </div>
          <div className="flex flex-col gap-3 px-3 py-2.5 sm:flex-row sm:items-center sm:justify-between sm:px-5">
            <ProjectSwitcher view={view} onSelect={chooseProject} onRetry={() => void load()} />
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono text-[11px] text-muted">
                {mode} · key{" "}
                {settings.apiKey ? (
                  key
                ) : (
                  <NavLink to={shellPath("settings")} className="!text-accent underline">
                    not set: paste one in Settings
                  </NavLink>
                )}
              </span>
              <TritonMark />
            </div>
          </div>
        </header>
        {menuOpen ? (
          <div className="fixed inset-0 z-40 lg:hidden">
            <button
              type="button"
              className="shell-scrim absolute inset-0 bg-ink/30"
              aria-label="Close menu"
              onClick={() => setMenuOpen(false)}
            />
            <div
              id="shell-menu"
              className="shell-menu absolute inset-y-0 left-0 flex w-[min(100%,280px)] flex-col bg-panel shadow-lg"
            >
              <div className="flex items-center justify-between border-b border-line px-3 py-2">
                <Brand compact />
                <button
                  type="button"
                  className="rounded-xl px-2 py-1 text-[13px] text-muted"
                  onClick={() => setMenuOpen(false)}
                >
                  Close
                </button>
              </div>
              <ShellNav />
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
    </ActiveProjectProvider>
  );
}

function Brand({ compact = false }: { compact?: boolean }) {
  return (
    <div className={compact ? "min-w-0" : "px-4 pb-2 pt-4"}>
      <div className="flex items-center gap-2">
        <span className="h-2 w-2 shrink-0 rounded-full bg-accent" aria-hidden />
        <span className="text-sm font-semibold tracking-tight text-ink">AI Core</span>
      </div>
      {compact ? null : <p className="mt-1 text-[11px] leading-4 text-muted">Ops console</p>}
    </div>
  );
}

function ShellNav() {
  return (
    <nav aria-label="Console" className="shell-nav flex-1 overflow-y-auto px-2 pb-4">
      {SHELL_NAV.map((group) => (
        <div key={group.id} className="mt-3 first:mt-2">
          <div className="px-2 pb-1 text-[10px] font-semibold uppercase tracking-[0.08em] text-muted">
            {group.label}
          </div>
          <div className="flex flex-col gap-px">
            {group.items.map((item) => (
              <NavLink
                key={item.id}
                to={shellPath(item.id)}
                end={item.id === "overview"}
                className={({ isActive }) =>
                  [
                    "rounded-xl px-2 py-1.5 text-[13px] leading-5 !no-underline",
                    isActive
                      ? "bg-accent-soft font-semibold !text-accent shadow-[inset_2px_0_0_var(--color-accent)]"
                      : "!text-muted hover:bg-paper hover:!text-ink",
                  ].join(" ")
                }
              >
                {item.label}
              </NavLink>
            ))}
          </div>
        </div>
      ))}
    </nav>
  );
}

function TritonMark() {
  return (
    <span
      className="inline-flex items-center gap-1.5 rounded-xl border border-line bg-paper px-2 py-1 text-[11px] font-medium text-muted"
      title="Triton serving stays a stub. live stays false, and this console does not offer infer."
    >
      <span className="h-1.5 w-1.5 rounded-full border border-current" aria-hidden />
      Triton · {TRITON_SHELL_STATUS}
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
        <div className="text-[10px] font-semibold uppercase tracking-[0.08em] text-muted">Project</div>
        <p role="status" className="mt-1 text-[13px] text-muted">
          Loading projects…
        </p>
      </div>
    );
  }

  if (view.status === "error") {
    return (
      <div className="shell-state min-w-0 flex-1" data-directory="error" role="alert">
        <div className="text-[10px] font-semibold uppercase tracking-[0.08em] text-muted">Project</div>
        <p className="error mt-1">Projects did not load</p>
        <p className="mt-0.5 break-words font-mono text-[11px] leading-4 text-muted">{view.message}</p>
        <button className="btn secondary mt-2" type="button" onClick={onRetry}>
          Retry
        </button>
      </div>
    );
  }

  if (view.status === "empty") {
    return (
      <div className="shell-state min-w-0 flex-1" data-directory="empty" role="status">
        <div className="text-[10px] font-semibold uppercase tracking-[0.08em] text-muted">Project</div>
        <p className="mt-1 text-[13px] text-ink">
          No projects yet.{" "}
          <NavLink to="/projects" className="font-semibold !text-accent !underline">
            Open Projects / Keys
          </NavLink>
        </p>
      </div>
    );
  }

  return (
    <div className="shell-state min-w-0 flex-1" data-directory="ready">
      <label className="block max-w-md" htmlFor="shell-project">
        <span className="text-[10px] font-semibold uppercase tracking-[0.08em] text-muted">Project</span>
        <select
          id="shell-project"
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
      <p className="mt-1 text-[11px] leading-4 text-muted">{SHELL_PROJECT_HINT}</p>
    </div>
  );
}
