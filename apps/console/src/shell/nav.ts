import { CONSOLE_PANELS, type PanelId } from "../services/catalog";

export type ShellNavItem = {
  id: PanelId;
  label: string;
};

export type ShellNavGroup = {
  id: string;
  label: string;
  items: ShellNavItem[];
};

/** Shell labels. Catalog titles and paths stay as they are so existing tests and routes hold. */
const LABELS: Record<PanelId, string> = {
  projects: "Projects / Keys",
  providerKeys: "Provider keys",
  media: "Datasets / Gallery",
  usage: "Usage / GPU",
  audit: "Audit",
  playground: "Playground",
  train: "Train",
  face: "Face quality",
  jobs: "Jobs",
  ocr: "OCR",
  images: "Images",
  rag: "RAG",
  streams: "Streams",
  guardrails: "Guardrails",
  adapters: "Adapters",
  vision: "Vision",
  gateway: "Voice / LLM",
  registry: "Registry",
  overview: "Overview",
  settings: "Settings",
};

function item(id: PanelId): ShellNavItem {
  return { id, label: LABELS[id] };
}

export const SHELL_NAV: ShellNavGroup[] = [
  {
    id: "operate",
    label: "Operate",
    items: [item("projects"), item("providerKeys"), item("media"), item("usage"), item("audit")],
  },
  {
    id: "labs",
    label: "Labs",
    items: [item("playground"), item("train"), item("face"), item("vision"), item("gateway"), item("registry")],
  },
  {
    id: "services",
    label: "Services",
    items: [item("jobs"), item("ocr"), item("images"), item("rag"), item("streams"), item("guardrails"), item("adapters")],
  },
  {
    id: "console",
    label: "Console",
    items: [item("overview"), item("settings")],
  },
];

/** Fixed shell copy. Not a health probe. Triton live stays false. */
export const TRITON_SHELL_STATUS = "not live";

export function shellLabel(id: PanelId): string {
  return LABELS[id];
}

export function shellPath(id: PanelId): string {
  const panel = CONSOLE_PANELS.find((row) => row.id === id);
  if (!panel) throw new Error(`Unknown panel: ${id}`);
  return panel.path;
}
