import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { CornerDownLeft, FolderKanban, Search, X } from "lucide-react";
import type { DirectoryProject } from "./directory";
import { panelIcon } from "./icons";
import { SHELL_NAV, shellPath } from "./nav";
import { projectLabel } from "./directory";
import type { PanelId } from "../services/catalog";

type PaletteEntry =
  | { kind: "panel"; id: PanelId; label: string; group: string; path: string }
  | { kind: "project"; id: string; label: string; sub: string };

export function CommandPalette({
  open,
  onClose,
  projects,
  onSelectProject,
}: {
  open: boolean;
  onClose: () => void;
  projects: DirectoryProject[];
  onSelectProject: (id: string) => void;
}) {
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  const [activeIdx, setActiveIdx] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  const entries = useMemo<PaletteEntry[]>(() => {
    const q = query.trim().toLowerCase();
    const list: PaletteEntry[] = [];
    for (const group of SHELL_NAV) {
      for (const item of group.items) {
        const path = shellPath(item.id);
        if (
          !q ||
          item.label.toLowerCase().includes(q) ||
          group.label.toLowerCase().includes(q) ||
          path.toLowerCase().includes(q)
        ) {
          list.push({ kind: "panel", id: item.id, label: item.label, group: group.label, path });
        }
      }
    }
    for (const p of projects) {
      const label = projectLabel(p);
      if (!q || label.toLowerCase().includes(q) || p.projectId.toLowerCase().includes(q)) {
        list.push({
          kind: "project",
          id: p.projectId,
          label,
          sub: `Switch active project (${p.source})`,
        });
      }
    }
    return list;
  }, [projects, query]);

  useEffect(() => {
    if (!open) {
      setQuery("");
      setActiveIdx(0);
      return;
    }
    const timer = window.setTimeout(() => inputRef.current?.focus(), 10);
    return () => window.clearTimeout(timer);
  }, [open]);

  useEffect(() => {
    setActiveIdx(0);
  }, [query]);

  if (!open) return null;

  function runEntry(entry: PaletteEntry) {
    if (entry.kind === "panel") {
      navigate(entry.path);
    } else {
      onSelectProject(entry.id);
    }
    onClose();
  }

  function handleKeyDown(e: React.KeyboardEvent) {
    if (e.key === "Escape") {
      e.preventDefault();
      onClose();
      return;
    }
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActiveIdx((i) => (entries.length ? (i + 1) % entries.length : 0));
      return;
    }
    if (e.key === "ArrowUp") {
      e.preventDefault();
      setActiveIdx((i) => (entries.length ? (i - 1 + entries.length) % entries.length : 0));
      return;
    }
    if (e.key === "Enter" && entries[activeIdx]) {
      e.preventDefault();
      runEntry(entries[activeIdx]);
    }
  }

  return (
    <div
      className="sv-cmd-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Command palette"
      onClick={onClose}
    >
      <div
        className="sv-cmd-palette card-surface"
        onClick={(e) => e.stopPropagation()}
        onKeyDown={handleKeyDown}
      >
        <div className="sv-cmd-input-row">
          <Search size={16} className="text-muted shrink-0" aria-hidden="true" />
          <input
            ref={inputRef}
            className="sv-cmd-input"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Jump to screen or switch project…"
            aria-label="Search screens and projects"
          />
          <button
            type="button"
            className="sv-icon-btn"
            onClick={onClose}
            aria-label="Close command palette"
          >
            <X size={14} />
          </button>
        </div>
        <div className="sv-cmd-list">
          {entries.length === 0 ? (
            <div className="px-3 py-6 text-center text-xs text-muted">No matching screens or projects.</div>
          ) : (
            entries.map((entry, idx) => {
              const selected = idx === activeIdx;
              return (
                <button
                  key={`${entry.kind}:${entry.id}`}
                  type="button"
                  className={`sv-cmd-item ${selected ? "is-selected" : ""}`}
                  onMouseEnter={() => setActiveIdx(idx)}
                  onClick={() => runEntry(entry)}
                >
                  <span className="flex items-center gap-2.5 min-w-0">
                    <span className="text-accent shrink-0" aria-hidden="true">
                      {entry.kind === "panel" ? panelIcon(entry.id, 15) : <FolderKanban size={15} />}
                    </span>
                    <span className="truncate text-[13px] font-medium">{entry.label}</span>
                  </span>
                  <span className="flex items-center gap-2 shrink-0 font-mono text-[11px] text-muted">
                    <span>{entry.kind === "panel" ? `${entry.group} · ${entry.path}` : entry.sub}</span>
                    {selected ? <CornerDownLeft size={12} aria-hidden="true" /> : null}
                  </span>
                </button>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
}
