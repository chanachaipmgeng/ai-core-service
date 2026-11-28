import { type ProcessId, processById } from "./catalog";
import { baseUrlFor, type ConsoleSettings } from "./settings";

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public body: string,
  ) {
    super(message);
  }
}

export async function apiFetch(
  settings: ConsoleSettings,
  processId: ProcessId,
  path: string,
  init: RequestInit = {},
): Promise<Response> {
  const base = baseUrlFor(settings, processId);
  const headers = new Headers(init.headers || {});
  if (!headers.has("X-API-Key") && settings.apiKey) {
    headers.set("X-API-Key", settings.apiKey);
  }
  const res = await fetch(`${base}${path}`, { ...init, headers });
  return res;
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

export async function pingProcess(
  settings: ConsoleSettings,
  processId: ProcessId,
): Promise<{ health: unknown; ready: unknown; ok: boolean; error?: string }> {
  const proc = processById(processId);
  try {
    const [hRes, rRes] = await Promise.all([
      fetch(`${baseUrlFor(settings, processId)}${proc.healthPath}`),
      fetch(`${baseUrlFor(settings, processId)}${proc.readyPath}`),
    ]);
    const health = hRes.ok ? await hRes.json() : { status: "error", http: hRes.status };
    const ready = rRes.ok ? await rRes.json() : { ready: false, http: rRes.status };
    return { health, ready, ok: hRes.ok && rRes.ok };
  } catch (e) {
    return { health: null, ready: null, ok: false, error: e instanceof Error ? e.message : String(e) };
  }
}
