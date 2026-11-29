import { ApiError } from "./api";
import { mgmtBase, type ConsoleSettings } from "./settings";

export const SERVICE_SCOPES = [
  "gateway",
  "face",
  "vision",
  "registry",
  "ocr",
  "rag",
  "stream",
  "guardrails",
  "inference",
] as const;
export type ServiceScope = (typeof SERVICE_SCOPES)[number];

export type ProjectRow = {
  projectId: string;
  name: string;
  rateLimitPerMin: number;
  tokenQuota: number;
  createdAt: string | null;
  source: "store" | "env";
};

export type KeyRow = {
  keyId: string | null;
  projectId: string;
  name: string;
  prefix: string | null;
  keyHash: string;
  scopes: string[];
  createdAt: string | null;
  revokedAt: string | null;
  source?: "store" | "env";
  key?: string;
  shownOnce?: boolean;
};

export type UsageRow = {
  projectId: string;
  requests: number;
  tokens: number;
  avgLatencyMs: number;
  errors: number;
};

export type AuditRow = {
  id: string;
  projectId: string;
  keyId: string | null;
  method: string;
  path: string;
  status: number;
  latencyMs: number;
  tokens: number;
  input: string;
  output: string;
  error: string | null;
  createdAt: string;
};

export type GpuWorker = {
  workerId: string;
  gpu: {
    name?: string | null;
    utilization?: number | null;
    memoryUsedMb?: number | null;
    memoryTotalMb?: number | null;
  } | null;
  reportedAt: string | null;
  detail: string | null;
};

export type GpuSnapshot = {
  available: boolean;
  detail: string;
  reportPath: string;
  reportShape: Record<string, unknown>;
  workers: GpuWorker[];
};

export function explain(error: unknown): string {
  if (error instanceof ApiError) {
    try {
      const body = JSON.parse(error.body) as { detail?: { error?: { message?: string } } };
      const message = body.detail?.error?.message;
      if (message) return message;
    } catch {
      /* keep the raw body */
    }
    return error.body || error.message;
  }
  return error instanceof Error ? error.message : String(error);
}

export async function mgmtBlob(settings: ConsoleSettings, path: string): Promise<Blob> {
  const headers = new Headers();
  if (settings.apiKey) headers.set("X-API-Key", settings.apiKey);
  const response = await fetch(`${mgmtBase(settings)}${path}`, { headers });
  if (!response.ok) {
    const text = await response.text();
    throw new ApiError(`mgmt ${path} → ${response.status}`, response.status, text);
  }
  return response.blob();
}

/** Raw exchange for routes whose body may be an upstream error or non-JSON. */
export async function mgmtExchange(
  settings: ConsoleSettings,
  path: string,
  init: RequestInit = {},
): Promise<{ ok: boolean; status: number; text: string }> {
  const headers = new Headers(init.headers || {});
  if (!headers.has("X-API-Key") && settings.apiKey) headers.set("X-API-Key", settings.apiKey);
  if (init.body && !headers.has("Content-Type") && typeof init.body === "string") {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetch(`${mgmtBase(settings)}${path}`, { ...init, headers });
  return { ok: response.ok, status: response.status, text: await response.text() };
}

export async function mgmtJson<T>(settings: ConsoleSettings, path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers || {});
  if (!headers.has("X-API-Key") && settings.apiKey) headers.set("X-API-Key", settings.apiKey);
  if (init.body && !headers.has("Content-Type") && typeof init.body === "string") {
    headers.set("Content-Type", "application/json");
  }
  const root = mgmtBase(settings);
  const response = await fetch(`${root}${path}`, { ...init, headers });
  const text = await response.text();
  if (!response.ok) {
    throw new ApiError(`mgmt ${path} → ${response.status}`, response.status, text);
  }
  return text ? (JSON.parse(text) as T) : ({} as T);
}
