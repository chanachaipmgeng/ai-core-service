import { ApiError, apiJson } from "./api";
import type { ConsoleSettings } from "./settings";

export type PlaygroundLab = "gateway" | "face" | "vision";

export type PlaygroundEvent = {
  id: string;
  lab: PlaygroundLab;
  action: string;
  ok: boolean;
  summary: string;
  requestPreview?: string | null;
  responsePreview?: string | null;
  createdAt: string;
};

const PREVIEW_CAP = 3500;

export function clipPreview(value: string): string {
  if (value.length <= PREVIEW_CAP) return value;
  return `${value.slice(0, PREVIEW_CAP - 1)}…`;
}

export async function rememberLab(
  settings: ConsoleSettings,
  event: {
    lab: PlaygroundLab;
    action: string;
    ok: boolean;
    summary: string;
    requestPreview?: string;
    responsePreview?: string;
  },
): Promise<boolean> {
  try {
    await apiJson(settings, "registry", "/v1/ops/history", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ...event,
        summary: clipPreview(event.summary),
        requestPreview: event.requestPreview ? clipPreview(event.requestPreview) : undefined,
        responsePreview: event.responsePreview ? clipPreview(event.responsePreview) : undefined,
      }),
    });
    return true;
  } catch {
    return false;
  }
}

export async function listHistory(
  settings: ConsoleSettings,
  lab?: PlaygroundLab,
): Promise<PlaygroundEvent[]> {
  const q = lab ? `?lab=${encodeURIComponent(lab)}&limit=40` : "?limit=40";
  const body = await apiJson<{ items: PlaygroundEvent[] }>(settings, "registry", `/v1/ops/history${q}`);
  return body.items || [];
}

export function historyError(e: unknown): string {
  return e instanceof ApiError ? `${e.message}\n${e.body}` : String(e);
}
