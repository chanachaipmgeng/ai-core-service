/** Panels that keep a project field. The shell select fills every one of them. */

export const PANEL_PROJECT_FIELDS = [
  "jobs",
  "ocr",
  "rag",
  "streams",
  "guardrails",
  "adapters",
  "media",
  "usage",
  "audit",
  "playground",
  "train",
  "face",
  "projects",
] as const;

export type PanelProjectField = (typeof PANEL_PROJECT_FIELDS)[number];

export const PANEL_PROJECT_FILES: Record<PanelProjectField, string> = {
  jobs: "JobsPanel.tsx",
  ocr: "OcrPanel.tsx",
  rag: "RagPanel.tsx",
  streams: "StreamsPanel.tsx",
  guardrails: "GuardrailsPanel.tsx",
  adapters: "AdaptersPanel.tsx",
  media: "MediaPanel.tsx",
  usage: "UsagePanel.tsx",
  audit: "AuditPanel.tsx",
  playground: "PlaygroundPanel.tsx",
  train: "TrainPanel.tsx",
  face: "FacePanel.tsx",
  projects: "ProjectsPanel.tsx",
};

/** A panel file is wired when it reads the shell project through one of these. */
export const PANEL_PROJECT_MARKERS = ["usePanelProject", "PanelProjectField", "fillPanelProject"] as const;

export const SHELL_PROJECT_HINT =
  "Remembered in this tab. Each screen's project field uses this selection.";

/**
 * A shell id replaces the panel field.
 * A blank shell (still loading, failed, or no projects) leaves the field as it is.
 */
export function fillPanelProject(shellProjectId: string, panelProjectId: string): string {
  const shell = shellProjectId.trim();
  if (shell) return shell;
  return panelProjectId;
}

export function fillPanelProjects(
  shellProjectId: string,
  fields: Partial<Record<PanelProjectField, string>> = {},
): Record<PanelProjectField, string> {
  const next = {} as Record<PanelProjectField, string>;
  for (const id of PANEL_PROJECT_FIELDS) {
    next[id] = fillPanelProject(shellProjectId, fields[id] ?? "");
  }
  return next;
}
