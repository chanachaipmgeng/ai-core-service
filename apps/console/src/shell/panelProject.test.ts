import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import {
  PANEL_PROJECT_FIELDS,
  PANEL_PROJECT_FILES,
  PANEL_PROJECT_MARKERS,
  SHELL_PROJECT_HINT,
  fillPanelProject,
  fillPanelProjects,
} from "./panelProject";

const shellDir = dirname(fileURLToPath(import.meta.url));

describe("fillPanelProject", () => {
  it("copies the shell id into the panel field", () => {
    expect(fillPanelProject("acme", "")).toBe("acme");
  });

  it("replaces the panel field when the shell selection changes", () => {
    expect(fillPanelProject("beta", "acme")).toBe("beta");
    expect(fillPanelProject("  beta  ", "acme")).toBe("beta");
  });

  it("leaves the panel field alone while the shell has no selection", () => {
    expect(fillPanelProject("", "acme")).toBe("acme");
    expect(fillPanelProject("   ", "acme")).toBe("acme");
  });
});

describe("fillPanelProjects", () => {
  it("fills every panel project field from the shell and updates them together", () => {
    const blank = fillPanelProjects("");
    expect(Object.keys(blank).sort()).toEqual([...PANEL_PROJECT_FIELDS].sort());
    expect(new Set(Object.values(blank))).toEqual(new Set([""]));

    const selected = fillPanelProjects("acme", blank);
    for (const id of PANEL_PROJECT_FIELDS) {
      expect(selected[id]).toBe("acme");
    }

    const edited = { ...selected, usage: "typed-locally", audit: "" };
    const changed = fillPanelProjects("beta", edited);
    for (const id of PANEL_PROJECT_FIELDS) {
      expect(changed[id]).toBe("beta");
    }

    const held = fillPanelProjects("", changed);
    expect(held).toEqual(changed);
  });
});

describe("panel wiring", () => {
  it("points the shell hint at the shared selection", () => {
    const shell = readFileSync(resolve(shellDir, "OpsShell.tsx"), "utf8");
    expect(SHELL_PROJECT_HINT).toContain("project field");
    expect(shell).toContain("SHELL_PROJECT_HINT");
    expect(shell).toContain("ActiveProjectProvider");
    expect(shell).not.toContain("keep their own project field");
  });

  it("reads the shell project from every panel that has a project field", () => {
    for (const id of PANEL_PROJECT_FIELDS) {
      const source = readFileSync(resolve(shellDir, "../panels", PANEL_PROJECT_FILES[id]), "utf8");
      const wired = PANEL_PROJECT_MARKERS.some((marker) => source.includes(marker));
      expect(wired, id).toBe(true);
    }
  });
});
