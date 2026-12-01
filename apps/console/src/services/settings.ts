import { CORE_PROCESSES, type ProcessId } from "./catalog";

const STORAGE_KEY = "ai-core-console-settings-v2";
/** The API key lives only in sessionStorage (this tab, until it closes). See ADR-017. */
const KEY_STORAGE_KEY = "ai-core-console-key-v1";

export type ConsoleSettings = {
  /** Pasted by the operator at runtime. Never baked into the bundle, never in localStorage. */
  apiKey: string;
  /** Preferred: single mgmt BFF (product-style one key + routed paths). */
  useMgmt: boolean;
  mgmtUrl: string;
  /** Legacy Vite per-process proxy */
  useProxy: boolean;
  urls: Record<ProcessId, string>;
};

/*
 * Static `import.meta.env.X` reads only. A dynamic `import.meta.env[name]` makes Vite inline
 * the whole env object, so any VITE_* value present at build time would land in the bundle.
 */
const URL_ENV: Record<ProcessId, string | undefined> = {
  gateway: import.meta.env.VITE_GATEWAY_URL,
  face: import.meta.env.VITE_FACE_URL,
  vision: import.meta.env.VITE_VISION_URL,
  registry: import.meta.env.VITE_REGISTRY_URL,
};

function envDefault(id: ProcessId): string {
  const proc = CORE_PROCESSES.find((p) => p.id === id)!;
  const fromEnv = URL_ENV[id];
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
    apiKey: "",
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

function storage(kind: "local" | "session"): Storage | null {
  try {
    const s = kind === "local" ? globalThis.localStorage : globalThis.sessionStorage;
    return s ?? null;
  } catch {
    return null;
  }
}

function readSessionKey(): string {
  try {
    return (storage("session")?.getItem(KEY_STORAGE_KEY) || "").trim();
  } catch {
    return "";
  }
}

export function loadSettings(): ConsoleSettings {
  const base = defaultSettings();
  const apiKey = readSessionKey();
  try {
    const local = storage("local");
    const raw = local?.getItem(STORAGE_KEY);
    if (!raw) return { ...base, apiKey };
    const parsed = JSON.parse(raw) as Partial<ConsoleSettings>;
    if ("apiKey" in parsed) {
      // Older builds persisted the key (often the baked service key) in localStorage. Drop it.
      delete parsed.apiKey;
      local?.setItem(STORAGE_KEY, JSON.stringify(parsed));
    }
    return {
      apiKey,
      useMgmt: typeof parsed.useMgmt === "boolean" ? parsed.useMgmt : base.useMgmt,
      mgmtUrl: typeof parsed.mgmtUrl === "string" ? parsed.mgmtUrl : base.mgmtUrl,
      useProxy: typeof parsed.useProxy === "boolean" ? parsed.useProxy : base.useProxy,
      urls: { ...base.urls, ...(parsed.urls || {}) },
    };
  } catch {
    return { ...base, apiKey };
  }
}

export function saveSettings(settings: ConsoleSettings): void {
  const { apiKey, ...rest } = settings;
  try {
    storage("local")?.setItem(STORAGE_KEY, JSON.stringify(rest));
  } catch {
    /* storage blocked: settings stay in memory */
  }
  try {
    const session = storage("session");
    const key = apiKey.trim();
    if (key) session?.setItem(KEY_STORAGE_KEY, key);
    else session?.removeItem(KEY_STORAGE_KEY);
  } catch {
    /* storage blocked: key stays in memory for this page */
  }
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
