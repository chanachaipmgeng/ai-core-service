import type { ConsoleSettings } from "./settings";
import { mgmtJson } from "./ops";

/** Upstream provider keys on /v1/mgmt/provider-keys (ADR-026). The console never sees a raw key back. */
export type ProviderId = "google" | "openai" | "elevenlabs";

export type ProviderInfo = {
  id: ProviderId;
  name: string;
  env: string;
  usedFor: string[];
  keys: number;
  enabledKeys: number;
};

export type ProviderKeyRow = {
  keyId: string;
  provider: ProviderId;
  label: string;
  masked: string;
  priority: number;
  enabled: boolean;
  lastTestStatus: number | null;
  lastTestOk: boolean | null;
  lastTestedAt: string | null;
  createdAt: string | null;
  updatedAt: string | null;
};

export type ProviderKeyList = { providers: ProviderInfo[]; keys: ProviderKeyRow[] };

const BASE = "/v1/mgmt/provider-keys";

export function listProviderKeys(settings: ConsoleSettings): Promise<ProviderKeyList> {
  return mgmtJson<ProviderKeyList>(settings, BASE);
}

export function addProviderKey(
  settings: ConsoleSettings,
  body: { provider: ProviderId; apiKey: string; label?: string; priority?: number },
): Promise<ProviderKeyRow> {
  return mgmtJson<ProviderKeyRow>(settings, BASE, { method: "POST", body: JSON.stringify(body) });
}

export function updateProviderKey(
  settings: ConsoleSettings,
  keyId: string,
  body: Partial<{ label: string; priority: number; enabled: boolean; apiKey: string }>,
): Promise<ProviderKeyRow> {
  return mgmtJson<ProviderKeyRow>(settings, `${BASE}/${encodeURIComponent(keyId)}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });
}

export async function deleteProviderKey(settings: ConsoleSettings, keyId: string): Promise<void> {
  await mgmtJson<unknown>(settings, `${BASE}/${encodeURIComponent(keyId)}`, { method: "DELETE" });
}

export function testProviderKey(settings: ConsoleSettings, keyId: string): Promise<ProviderKeyRow> {
  return mgmtJson<ProviderKeyRow>(settings, `${BASE}/${encodeURIComponent(keyId)}/test`, { method: "POST" });
}

/** Rows for one provider in the order the gateway tries them. */
export function keysFor(rows: ProviderKeyRow[], provider: ProviderId): ProviderKeyRow[] {
  return rows
    .filter((row) => row.provider === provider)
    .sort((a, b) => a.priority - b.priority || String(a.createdAt).localeCompare(String(b.createdAt)));
}

/**
 * Priorities that move one key up or down by one place. Returns the two rows to patch, or [] at an edge.
 * Equal priorities are spread first so the swap is visible.
 */
export function swapPriorities(
  ordered: ProviderKeyRow[],
  keyId: string,
  direction: -1 | 1,
): { keyId: string; priority: number }[] {
  const index = ordered.findIndex((row) => row.keyId === keyId);
  const other = index + direction;
  if (index < 0 || other < 0 || other >= ordered.length) return [];
  const a = ordered[index];
  const b = ordered[other];
  if (a.priority === b.priority) {
    const low = Math.min(index, other);
    return [
      { keyId: ordered[low + 1].keyId, priority: (low + 1) * 10 },
      { keyId: ordered[low].keyId, priority: (low + 2) * 10 },
    ];
  }
  return [
    { keyId: a.keyId, priority: b.priority },
    { keyId: b.keyId, priority: a.priority },
  ];
}

export type TestTone = "ok" | "bad" | "idle";

export function testSummary(row: ProviderKeyRow): { tone: TestTone; text: string } {
  if (row.lastTestStatus === null || row.lastTestStatus === undefined) return { tone: "idle", text: "not tested" };
  if (row.lastTestOk) return { tone: "ok", text: `ok · ${row.lastTestStatus}` };
  const meaning: Record<number, string> = {
    0: "unreachable",
    400: "rejected",
    401: "invalid key",
    402: "payment required",
    403: "forbidden",
    429: "rate limited",
  };
  return { tone: "bad", text: `${meaning[row.lastTestStatus] ?? "failed"} · ${row.lastTestStatus}` };
}
