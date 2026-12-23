import { describe, expect, it } from "vitest";
import { keysFor, swapPriorities, testSummary, type ProviderKeyRow } from "./providerKeys";

function row(keyId: string, priority: number, extra: Partial<ProviderKeyRow> = {}): ProviderKeyRow {
  return {
    keyId,
    provider: "google",
    label: keyId,
    masked: "••••abcd",
    priority,
    enabled: true,
    lastTestStatus: null,
    lastTestOk: null,
    lastTestedAt: null,
    createdAt: `2026-12-22T00:00:0${keyId.length}Z`,
    updatedAt: null,
    ...extra,
  };
}

describe("provider keys", () => {
  it("orders one provider's keys by priority", () => {
    const rows = [row("b", 20), row("a", 10), row("x", 5, { provider: "openai" })];
    expect(keysFor(rows, "google").map((r) => r.keyId)).toEqual(["a", "b"]);
  });

  it("swaps priorities with the neighbour and stops at the edges", () => {
    const ordered = [row("a", 10), row("b", 20), row("c", 30)];
    expect(swapPriorities(ordered, "b", -1)).toEqual([
      { keyId: "b", priority: 10 },
      { keyId: "a", priority: 20 },
    ]);
    expect(swapPriorities(ordered, "a", -1)).toEqual([]);
    expect(swapPriorities(ordered, "c", 1)).toEqual([]);
  });

  it("spreads equal priorities so a move is visible", () => {
    const ordered = [row("a", 10), row("b", 10)];
    expect(swapPriorities(ordered, "b", -1)).toEqual([
      { keyId: "b", priority: 10 },
      { keyId: "a", priority: 20 },
    ]);
  });

  it("explains test results", () => {
    expect(testSummary(row("a", 1)).tone).toBe("idle");
    expect(testSummary(row("a", 1, { lastTestStatus: 200, lastTestOk: true }))).toEqual({ tone: "ok", text: "ok · 200" });
    expect(testSummary(row("a", 1, { lastTestStatus: 402, lastTestOk: false })).text).toBe("payment required · 402");
  });
});
