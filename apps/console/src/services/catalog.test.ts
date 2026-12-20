import { describe, expect, it } from "vitest";
import { CORE_PROCESSES, CONSOLE_PANELS, processById } from "./catalog";
import { baseUrlFor, defaultSettings } from "./settings";

describe("catalog", () => {
  it("lists four core processes with product env hints", () => {
    expect(CORE_PROCESSES).toHaveLength(4);
    expect(CORE_PROCESSES.map((p) => p.id)).toEqual(["gateway", "face", "vision", "registry"]);
    expect(processById("gateway").productEnvHint).toBe("AI_CORE_GATEWAY_URL");
  });

  it("includes overview, live labs, and settings panels", () => {
    expect(CONSOLE_PANELS.some((p) => p.id === "overview")).toBe(true);
    expect(CONSOLE_PANELS.some((p) => p.id === "face")).toBe(true);
    expect(CONSOLE_PANELS.some((p) => p.id === "playground")).toBe(true);
    expect(CONSOLE_PANELS.some((p) => p.id === "train")).toBe(true);
    expect(CONSOLE_PANELS.find((p) => p.id === "playground")?.path).toBe("/playground");
    expect(CONSOLE_PANELS.some((p) => p.id === "projects")).toBe(true);
    expect(CONSOLE_PANELS.some((p) => p.id === "usage")).toBe(true);
    expect(CONSOLE_PANELS.some((p) => p.id === "audit")).toBe(true);
    expect(CONSOLE_PANELS.find((p) => p.id === "projects")?.path).toBe("/projects");
    expect(CONSOLE_PANELS.some((p) => p.id === "settings")).toBe(true);
    expect(CONSOLE_PANELS.find((p) => p.id === "train")?.path).toBe("/train");
    expect(CONSOLE_PANELS.find((p) => p.id === "media")?.path).toBe("/media");
    expect(CONSOLE_PANELS.find((p) => p.id === "media")?.title).toBe("Datasets");
    expect(CONSOLE_PANELS.find((p) => p.id === "jobs")?.path).toBe("/jobs");
    expect(CONSOLE_PANELS.find((p) => p.id === "ocr")?.path).toBe("/ocr");
    expect(CONSOLE_PANELS.find((p) => p.id === "images")?.path).toBe("/images");
    expect(CONSOLE_PANELS.find((p) => p.id === "rag")?.path).toBe("/rag");
    expect(CONSOLE_PANELS.find((p) => p.id === "streams")?.path).toBe("/streams");
    expect(CONSOLE_PANELS.find((p) => p.id === "guardrails")?.path).toBe("/guardrails");
    expect(CONSOLE_PANELS.find((p) => p.id === "adapters")?.path).toBe("/adapters");
  });
});

describe("settings routing", () => {
  it("routes through mgmt /v1/core/{process} by default", () => {
    const s = defaultSettings();
    expect(s.useMgmt).toBe(true);
    expect(baseUrlFor(s, "face")).toMatch(/\/v1\/core\/face$/);
  });

  it("falls back to direct process URLs when mgmt off", () => {
    const s = { ...defaultSettings(), useMgmt: false, useProxy: false };
    expect(baseUrlFor(s, "gateway")).toContain("8088");
  });
});
