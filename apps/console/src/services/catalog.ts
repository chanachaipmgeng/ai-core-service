/** Extensible catalog of ai-core processes + console panels. */

export type ProcessId = "gateway" | "face" | "vision" | "registry";

export type PanelId =
  | "overview"
  | "projects"
  | "providerKeys"
  | "settings"
  | "gateway"
  | "face"
  | "vision"
  | "playground"
  | "train"
  | "media"
  | "registry"
  | "jobs"
  | "ocr"
  | "images"
  | "rag"
  | "streams"
  | "guardrails"
  | "adapters"
  | "usage"
  | "audit";

export type CoreProcess = {
  id: ProcessId;
  name: string;
  defaultPort: number;
  /** Vite env key for direct base URL */
  baseUrlEnv: keyof ImportMetaEnv;
  /** Dev-proxy path prefix when VITE_USE_PROXY=true (legacy per-process) */
  proxyPath: string;
  /** Path under mgmt BFF `/v1/core/{id}` */
  coreProxyPrefix: string;
  healthPath: string;
  readyPath: string;
  productEnvHint: string;
};

export type ConsolePanel = {
  id: PanelId;
  title: string;
  path: string;
  processId: ProcessId | null;
};

export const CORE_PROCESSES: CoreProcess[] = [
  {
    id: "gateway",
    name: "Gateway",
    defaultPort: 8088,
    baseUrlEnv: "VITE_GATEWAY_URL",
    proxyPath: "/proxy/gateway",
    coreProxyPrefix: "/v1/core/gateway",
    healthPath: "/health",
    readyPath: "/ready",
    productEnvHint: "AI_CORE_GATEWAY_URL",
  },
  {
    id: "face",
    name: "Face",
    defaultPort: 8089,
    baseUrlEnv: "VITE_FACE_URL",
    proxyPath: "/proxy/face",
    coreProxyPrefix: "/v1/core/face",
    healthPath: "/health",
    readyPath: "/ready",
    productEnvHint: "AI_CORE_FACE_URL",
  },
  {
    id: "vision",
    name: "Vision",
    defaultPort: 8090,
    baseUrlEnv: "VITE_VISION_URL",
    proxyPath: "/proxy/vision",
    coreProxyPrefix: "/v1/core/vision",
    healthPath: "/health",
    readyPath: "/ready",
    productEnvHint: "AI_CORE_VISION_URL",
  },
  {
    id: "registry",
    name: "Registry",
    defaultPort: 8091,
    baseUrlEnv: "VITE_REGISTRY_URL",
    proxyPath: "/proxy/registry",
    coreProxyPrefix: "/v1/core/registry",
    healthPath: "/health",
    readyPath: "/ready",
    productEnvHint: "AI_CORE_REGISTRY_URL",
  },
];

export const CONSOLE_PANELS: ConsolePanel[] = [
  { id: "overview", title: "Overview", path: "/", processId: null },
  { id: "projects", title: "Projects", path: "/projects", processId: null },
  { id: "providerKeys", title: "Provider keys", path: "/provider-keys", processId: null },
  { id: "face", title: "Face lab", path: "/face", processId: "face" },
  { id: "vision", title: "Vision lab", path: "/vision", processId: "vision" },
  { id: "gateway", title: "Voice / LLM", path: "/gateway", processId: "gateway" },
  { id: "playground", title: "Playground", path: "/playground", processId: null },
  { id: "train", title: "Train lab", path: "/train", processId: "registry" },
  { id: "media", title: "Datasets", path: "/media", processId: null },
  { id: "registry", title: "Registry", path: "/registry", processId: "registry" },
  { id: "jobs", title: "Jobs", path: "/jobs", processId: null },
  { id: "ocr", title: "OCR", path: "/ocr", processId: null },
  { id: "images", title: "Images", path: "/images", processId: null },
  { id: "rag", title: "RAG", path: "/rag", processId: null },
  { id: "streams", title: "Streams", path: "/streams", processId: null },
  { id: "guardrails", title: "Guardrails", path: "/guardrails", processId: null },
  { id: "adapters", title: "Adapters", path: "/adapters", processId: null },
  { id: "usage", title: "Usage / GPU", path: "/usage", processId: null },
  { id: "audit", title: "Audit", path: "/audit", processId: null },
  { id: "settings", title: "Settings", path: "/settings", processId: null },
];

export function processById(id: ProcessId): CoreProcess {
  const p = CORE_PROCESSES.find((x) => x.id === id);
  if (!p) throw new Error(`Unknown process: ${id}`);
  return p;
}
