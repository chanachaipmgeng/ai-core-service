/** Honest project-switcher states. Names come from the caller; this never fills in a sample project. */

export type DirectoryProject = {
  projectId: string;
  name: string;
  source: "store" | "env";
};

export type DirectoryView =
  | { status: "loading" }
  | { status: "error"; message: string }
  | { status: "empty" }
  | { status: "ready"; projects: DirectoryProject[]; selectedId: string };

export function directoryView(
  phase: "loading" | "error" | "ready",
  projects: DirectoryProject[],
  message: string,
  preferredId: string,
): DirectoryView {
  if (phase === "loading") return { status: "loading" };
  if (phase === "error") {
    const trimmed = message.trim();
    return { status: "error", message: trimmed || "Could not load projects." };
  }
  if (projects.length === 0) return { status: "empty" };
  const selectedId = projects.some((row) => row.projectId === preferredId)
    ? preferredId
    : projects[0].projectId;
  return { status: "ready", projects, selectedId };
}

export function projectLabel(project: DirectoryProject): string {
  const name = project.name.trim();
  const source = project.source === "env" ? "environment" : "store";
  if (!name || name === project.projectId) return `${project.projectId} · ${source}`;
  return `${name} · ${project.projectId} · ${source}`;
}
