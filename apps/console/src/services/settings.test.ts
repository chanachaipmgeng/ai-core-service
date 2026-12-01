import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { defaultSettings, loadSettings, saveSettings } from "./settings";

class MemoryStorage {
  private data = new Map<string, string>();
  getItem(k: string) {
    return this.data.has(k) ? this.data.get(k)! : null;
  }
  setItem(k: string, v: string) {
    this.data.set(k, String(v));
  }
  removeItem(k: string) {
    this.data.delete(k);
  }
  clear() {
    this.data.clear();
  }
}

const SETTINGS = "ai-core-console-settings-v2";
const KEY = "ai-core-console-key-v1";

describe("console API key handling (ADR-017)", () => {
  let local: MemoryStorage;
  let session: MemoryStorage;

  beforeEach(() => {
    local = new MemoryStorage();
    session = new MemoryStorage();
    vi.stubGlobal("localStorage", local);
    vi.stubGlobal("sessionStorage", session);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("ships no default key", () => {
    expect(defaultSettings().apiKey).toBe("");
    expect(loadSettings().apiKey).toBe("");
  });

  it("keeps the key in sessionStorage only", () => {
    saveSettings({ ...defaultSettings(), apiKey: " op-key " });
    expect(session.getItem(KEY)).toBe("op-key");
    expect(local.getItem(SETTINGS)).not.toContain("op-key");
    expect(JSON.parse(local.getItem(SETTINGS)!)).not.toHaveProperty("apiKey");
    expect(loadSettings().apiKey).toBe("op-key");
  });

  it("clears the session key when emptied", () => {
    saveSettings({ ...defaultSettings(), apiKey: "op-key" });
    saveSettings({ ...defaultSettings(), apiKey: "" });
    expect(session.getItem(KEY)).toBeNull();
  });

  it("drops a key an older build left in localStorage", () => {
    local.setItem(SETTINGS, JSON.stringify({ apiKey: "dev-key-change-me", useMgmt: false }));
    const s = loadSettings();
    expect(s.apiKey).toBe("");
    expect(s.useMgmt).toBe(false);
    expect(local.getItem(SETTINGS)).not.toContain("dev-key-change-me");
  });

  it("works when storage is unavailable", () => {
    vi.unstubAllGlobals();
    vi.stubGlobal("localStorage", undefined);
    vi.stubGlobal("sessionStorage", undefined);
    expect(() => saveSettings({ ...defaultSettings(), apiKey: "k" })).not.toThrow();
    expect(loadSettings().apiKey).toBe("");
  });
});
