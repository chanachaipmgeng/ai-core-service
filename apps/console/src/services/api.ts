import { type ProcessId, processById } from "./catalog";
import { baseUrlFor, mgmtBase, type ConsoleSettings } from "./settings";

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public body: string,
  ) {
    super(message);
  }
}

function withApiKey(settings: ConsoleSettings, init: RequestInit = {}): Headers {
  const headers = new Headers(init.headers || {});
  if (!headers.has("X-API-Key") && settings.apiKey) {
    headers.set("X-API-Key", settings.apiKey);
  }
  return headers;
}

export async function apiFetch(
  settings: ConsoleSettings,
  processId: ProcessId,
  path: string,
  init: RequestInit = {},
): Promise<Response> {
  const base = baseUrlFor(settings, processId);
  const headers = withApiKey(settings, init);
  return fetch(`${base}${path}`, { ...init, headers });
}

export async function apiJson<T>(
  settings: ConsoleSettings,
  processId: ProcessId,
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const res = await apiFetch(settings, processId, path, init);
  const text = await res.text();
  if (!res.ok) {
    throw new ApiError(`${processById(processId).name} ${path} → ${res.status}`, res.status, text);
  }
  return text ? (JSON.parse(text) as T) : ({} as T);
}

export type ProcessPing = {
  health: unknown;
  ready: unknown;
  ok: boolean;
  latencyMs?: number;
  error?: string;
};

export async function pingProcess(
  settings: ConsoleSettings,
  processId: ProcessId,
): Promise<ProcessPing> {
  const proc = processById(processId);
  const started = performance.now();
  try {
    const [hRes, rRes] = await Promise.all([
      fetch(`${baseUrlFor(settings, processId)}${proc.healthPath}`),
      fetch(`${baseUrlFor(settings, processId)}${proc.readyPath}`),
    ]);
    const health = hRes.ok ? await hRes.json() : { status: "error", http: hRes.status };
    const ready = rRes.ok ? await rRes.json() : { ready: false, http: rRes.status };
    return {
      health,
      ready,
      ok: hRes.ok && rRes.ok,
      latencyMs: Math.round(performance.now() - started),
    };
  } catch (e) {
    return {
      health: null,
      ready: null,
      ok: false,
      latencyMs: Math.round(performance.now() - started),
      error: e instanceof Error ? e.message : String(e),
    };
  }
}

export type MgmtStatus = {
  ok: boolean;
  processes: Array<{
    id: ProcessId;
    baseUrl: string;
    ok: boolean;
    latencyMs: number;
    health: unknown;
    ready: unknown;
    error?: string | null;
  }>;
};

/** Prefer aggregate /v1/mgmt/status when mgmt mode is on. */
export async function fetchMgmtStatus(settings: ConsoleSettings): Promise<MgmtStatus | null> {
  if (!settings.useMgmt) return null;
  const root = mgmtBase(settings);
  const res = await fetch(`${root}/v1/mgmt/status`, {
    headers: withApiKey(settings),
  });
  if (!res.ok) {
    throw new ApiError(`mgmt status → ${res.status}`, res.status, await res.text());
  }
  return res.json() as Promise<MgmtStatus>;
}
