import { describe, expect, it } from "vitest";
import { CONSOLE_PANELS, CORE_PROCESSES, processById } from "./catalog";

describe("service catalog", () => {
  it("lists four core processes with unique ports", () => {
    expect(CORE_PROCESSES).toHaveLength(4);
    const ports = CORE_PROCESSES.map((p) => p.defaultPort);
    expect(new Set(ports).size).toBe(4);
  });

  it("resolves processById", () => {
    expect(processById("registry").defaultPort).toBe(8091);
  });

  it("includes overview and settings panels", () => {
    const ids = CONSOLE_PANELS.map((p) => p.id);
    expect(ids).toContain("overview");
    expect(ids).toContain("settings");
    expect(ids).toContain("registry");
  });
});
