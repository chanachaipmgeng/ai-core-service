/** Extensible catalog of ai-core processes + console panels. */

export type ProcessId = "gateway" | "face" | "vision" | "registry";

export type PanelId =
  | "overview"
  | "settings"
  | "gateway"
  | "face"
  | "vision"
  | "registry";

export type CoreProcess = {
  id: ProcessId;
  name: string;
  defaultPort: number;
  /** Vite env key for direct base URL */
  baseUrlEnv: keyof ImportMetaEnv;
  /** Dev-proxy path prefix when VITE_USE_PROXY=true */
  proxyPath: string;
  healthPath: string;
  readyPath: string;
};

export type ConsolePanel = {
  id: PanelId;
  title: string;
  path: string;
  /** Process this panel primarily exercises (settings/overview are null) */
  processId: ProcessId | null;
};

export const CORE_PROCESSES: CoreProcess[] = [
  {
    id: "gateway",
    name: "Gateway",
    defaultPort: 8088,
    baseUrlEnv: "VITE_GATEWAY_URL",
    proxyPath: "/proxy/gateway",
    healthPath: "/health",
    readyPath: "/ready",
  },
  {
    id: "face",
    name: "Face",
    defaultPort: 8089,
    baseUrlEnv: "VITE_FACE_URL",
    proxyPath: "/proxy/face",
    healthPath: "/health",
    readyPath: "/ready",
  },
  {
    id: "vision",
    name: "Vision",
    defaultPort: 8090,
    baseUrlEnv: "VITE_VISION_URL",
    proxyPath: "/proxy/vision",
    healthPath: "/health",
    readyPath: "/ready",
  },
  {
    id: "registry",
    name: "Registry",
    defaultPort: 8091,
    baseUrlEnv: "VITE_REGISTRY_URL",
    proxyPath: "/proxy/registry",
    healthPath: "/health",
    readyPath: "/ready",
  },
];

export const CONSOLE_PANELS: ConsolePanel[] = [
  { id: "overview", title: "Overview", path: "/", processId: null },
  { id: "gateway", title: "Gateway", path: "/gateway", processId: "gateway" },
  { id: "face", title: "Face", path: "/face", processId: "face" },
  { id: "vision", title: "Vision", path: "/vision", processId: "vision" },
  { id: "registry", title: "Registry", path: "/registry", processId: "registry" },
  { id: "settings", title: "Settings", path: "/settings", processId: null },
];

export function processById(id: ProcessId): CoreProcess {
  const p = CORE_PROCESSES.find((x) => x.id === id);
  if (!p) throw new Error(`Unknown process: ${id}`);
  return p;
}
