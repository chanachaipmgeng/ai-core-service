import { CORE_PROCESSES, type ProcessId } from "./catalog";

const STORAGE_KEY = "ai-core-console-settings-v1";

export type ConsoleSettings = {
  apiKey: string;
  useProxy: boolean;
  urls: Record<ProcessId, string>;
};

function envDefault(id: ProcessId): string {
  const proc = CORE_PROCESSES.find((p) => p.id === id)!;
  const fromEnv = import.meta.env[proc.baseUrlEnv];
  if (typeof fromEnv === "string" && fromEnv.trim()) return fromEnv.replace(/\/$/, "");
  return `http://127.0.0.1:${proc.defaultPort}`;
}

export function defaultSettings(): ConsoleSettings {
  const useProxy = (import.meta.env.VITE_USE_PROXY || "").toLowerCase() === "true";
  return {
    apiKey: (import.meta.env.VITE_API_KEY || "dev-key-change-me").trim(),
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

export function baseUrlFor(settings: ConsoleSettings, id: ProcessId): string {
  const proc = CORE_PROCESSES.find((p) => p.id === id)!;
  if (settings.useProxy) return proc.proxyPath;
  return (settings.urls[id] || envDefault(id)).replace(/\/$/, "");
}
