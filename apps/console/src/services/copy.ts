import { mgmtJson, type ProjectRow } from "./ops";
import type { ConsoleSettings } from "./settings";

/** Cross-project copy (ADR-020). Service key only: POST /v1/mgmt/copy. */
export type CopyKind = "media" | "rag";

export type CopyResult = {
  kind: CopyKind;
  fromProjectId: string;
  toProjectId: string;
  copied: number;
  items: { sourceId: string; id: string }[];
};

/** Projects a row can be copied to. Media rows exist only for ops-store projects. */
export function copyTargets(projects: ProjectRow[], fromProjectId: string, kind: CopyKind): ProjectRow[] {
  return projects.filter(
    (row) => row.projectId !== fromProjectId && (kind === "rag" || row.source === "store"),
  );
}

export function copyToProject(
  settings: ConsoleSettings,
  kind: CopyKind,
  fromProjectId: string,
  toProjectId: string,
  ids: string[],
): Promise<CopyResult> {
  return mgmtJson<CopyResult>(settings, "/v1/mgmt/copy", {
    method: "POST",
    body: JSON.stringify({ kind, fromProjectId, toProjectId, ids }),
  });
}
