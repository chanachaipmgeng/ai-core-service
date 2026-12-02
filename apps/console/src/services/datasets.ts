import { ApiError, apiFetch, apiJson } from "./api";
import type { ConsoleSettings } from "./settings";

/** Annotate round trip (ADR-019): registry /v1/datasets/{id}, /export, /import. */
export type DatasetInfo = {
  datasetId: string;
  datasetUri: string;
  bytes: number;
  path?: string | null;
  createdAt?: string | null;
  revision: number;
  updatedAt?: string | null;
  source: "stage" | "import";
  files?: number | null;
  editorUrl?: string | null;
};

export type DatasetExport = { blob: Blob; revision: number | null; filename: string };

const DATASET_ID = /^[0-9a-f]{12}$/;

export function isDatasetId(value: string): boolean {
  return DATASET_ID.test(value.trim());
}

export function revisionOf(header: string | null): number | null {
  if (!header || !/^\d+$/.test(header.trim())) return null;
  const n = Number(header.trim());
  return n >= 1 ? n : null;
}

/** Name from Content-Disposition, else `dataset-{id}-r{rev}.zip`. Never a path. */
export function exportFilename(disposition: string | null, id: string, revision: number | null): string {
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(disposition || "");
  const raw = match ? decodeURIComponent(match[1]) : "";
  const name = raw.split(/[\\/]/).pop() || "";
  if (name && name !== "." && name !== "..") return name;
  return revision ? `dataset-${id}-r${revision}.zip` : `dataset-${id}.zip`;
}

/** Editor links are http(s) only; anything else is not rendered. */
export function safeEditorUrl(url: string | null | undefined): string | null {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed.toString() : null;
  } catch {
    return null;
  }
}

function path(id: string, suffix = ""): string {
  if (!isDatasetId(id)) throw new Error("datasetId is 12 lowercase hex characters");
  return `/v1/datasets/${id.trim()}${suffix}`;
}

export function getDataset(settings: ConsoleSettings, id: string): Promise<DatasetInfo> {
  return apiJson<DatasetInfo>(settings, "registry", path(id));
}

export async function exportDataset(settings: ConsoleSettings, id: string): Promise<DatasetExport> {
  const res = await apiFetch(settings, "registry", path(id, "/export"));
  if (!res.ok) throw new ApiError(`export ${res.status}`, res.status, await res.text());
  const revision = revisionOf(res.headers.get("X-Dataset-Revision"));
  return {
    blob: await res.blob(),
    revision,
    filename: exportFilename(res.headers.get("Content-Disposition"), id.trim(), revision),
  };
}

export async function importDataset(
  settings: ConsoleSettings,
  id: string,
  file: File,
  expectedRevision: number | null,
): Promise<DatasetInfo> {
  const form = new FormData();
  form.append("file", file, file.name);
  if (expectedRevision) form.append("expectedRevision", String(expectedRevision));
  const res = await apiFetch(settings, "registry", path(id, "/import"), { method: "POST", body: form });
  const text = await res.text();
  if (!res.ok) throw new ApiError(`import ${res.status}`, res.status, text);
  return JSON.parse(text) as DatasetInfo;
}
