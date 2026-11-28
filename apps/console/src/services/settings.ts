import { CORE_PROCESSES, type ProcessId } from "./catalog";

const STORAGE_KEY = "ai-core-console-settings-v2";

export type ConsoleSettings = {
  apiKey: string;
  /** Preferred: single mgmt BFF (product-style one key + routed paths). */
  useMgmt: boolean;
  mgmtUrl: string;
  /** Legacy Vite per-process proxy */
  useProxy: boolean;
  urls: Record<ProcessId, string>;
};

function envDefault(id: ProcessId): string {
  const proc = CORE_PROCESSES.find((p) => p.id === id)!;
  const fromEnv = import.meta.env[proc.baseUrlEnv];
  if (typeof fromEnv === "string" && fromEnv.trim()) return fromEnv.replace(/\/$/, "");
  return `http://127.0.0.1:${proc.defaultPort}`;
}

function mgmtDefault(): string {
  const fromEnv = import.meta.env.VITE_MGMT_URL;
  if (typeof fromEnv === "string" && fromEnv.trim()) return fromEnv.replace(/\/$/, "");
  // Same-origin via nginx/vite proxy when empty → relative
  if ((import.meta.env.VITE_MGMT_SAME_ORIGIN || "").toLowerCase() === "true") return "";
  return "http://127.0.0.1:8093";
}

export function defaultSettings(): ConsoleSettings {
  const useProxy = (import.meta.env.VITE_USE_PROXY || "").toLowerCase() === "true";
  const useMgmtEnv = (import.meta.env.VITE_USE_MGMT || "true").toLowerCase();
  return {
    apiKey: (import.meta.env.VITE_API_KEY || "dev-key-change-me").trim(),
    useMgmt: useMgmtEnv !== "false",
    mgmtUrl: mgmtDefault(),
    useProxy,
    urls: {
      gateway: envDefault("gateway"),
      face: envDefault("face"),
      vision: envDefault("vision"),
      registry: envDefault("registry"),
    },
  };
}

export function loadSettings(): ConsoleSettings {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return defaultSettings();
    const parsed = JSON.parse(raw) as Partial<ConsoleSettings>;
    const base = defaultSettings();
    return {
      apiKey: typeof parsed.apiKey === "string" ? parsed.apiKey : base.apiKey,
      useMgmt: typeof parsed.useMgmt === "boolean" ? parsed.useMgmt : base.useMgmt,
      mgmtUrl: typeof parsed.mgmtUrl === "string" ? parsed.mgmtUrl : base.mgmtUrl,
      useProxy: typeof parsed.useProxy === "boolean" ? parsed.useProxy : base.useProxy,
      urls: { ...base.urls, ...(parsed.urls || {}) },
    };
  } catch {
    return defaultSettings();
  }
}

export function saveSettings(settings: ConsoleSettings): void {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(settings));
}

/** Resolve base URL for a process — mgmt BFF first (product cutover pattern). */
export function baseUrlFor(settings: ConsoleSettings, id: ProcessId): string {
  const proc = CORE_PROCESSES.find((p) => p.id === id)!;
  if (settings.useMgmt) {
    const root = (settings.mgmtUrl || "").replace(/\/$/, "");
    return `${root}${proc.coreProxyPrefix}`;
  }
  if (settings.useProxy) return proc.proxyPath;
  return (settings.urls[id] || envDefault(id)).replace(/\/$/, "");
}

export function mgmtBase(settings: ConsoleSettings): string {
  return (settings.mgmtUrl || "").replace(/\/$/, "");
}
