/** Request bodies and honesty flags for BFF routes the labs do not proxy. */

export const CORE_JOB_TYPES = ["train", "video", "ocr", "stream", "rag"] as const;
export type CoreJobType = (typeof CORE_JOB_TYPES)[number];

export const STREAM_KINDS = ["rtsp", "webrtc", "audio"] as const;
export type StreamKind = (typeof STREAM_KINDS)[number];

export const TERMINAL_JOB_STATUSES = ["succeeded", "failed", "cancelled"] as const;

export const JOB_WATCH_STORAGE_KEY = "ai-core-console-job-watch-v1";

/** Triton infer stays off this console. The route itself answers 503. */
export const TRITON_INFER_OFFERED = false;

/** Same names as .env.example, deploy compose, and the BFF settings. */
export const SERVING_ENV_NAMES = ["TRITON_URL", "VLLM_URL", "TGI_URL", "LLM_MODEL_ID"] as const;
export type ServingEnvName = (typeof SERVING_ENV_NAMES)[number];

export const SERVING_NOTE =
  "Health is a probe. Chat and infer stay off until that URL answers. A Triton probe does not set live, and Triton infer stays 503.";

export const SURFACE_NOTES = {
  jobs: "The BFF has no job list. This screen shows ids you submit or look up, for this key's project.",
  ocr: "UTF-8 text and a digital PDF text layer are read here. A PDF with no text layer is rasterized on CPU and read with RapidOCR. PNG and JPEG pixels are read with RapidOCR and pixel_ocr=true. Other images stay empty, and no text is invented. live_model stays false.",
  rag: "Chunks and vectors are stored for this project_id using the ops-store backend (memory, fs, or postgres). Query reads that index. The default embedder is the local token hash. This is not GraphRAG.",
  stream: "A source is stored with ingest=false and live=false. The status job records the registration. The process leaves the URL closed.",
  guardrails: "PII and prompt-injection checks use the rule engine. model_invoked is false. A failed eval with block promote stops activate and deploy for that project and model version.",
  adapters: SERVING_NOTE,
} as const;

export const JOB_TYPE_NOTES: Record<CoreJobType, string> = {
  train: "Handed to registry when JOB_TRAIN_EXECUTOR=registry.",
  video: "Status only. The worker records the job and leaves the video closed.",
  ocr: "Runs text, PDF, and PNG/JPEG OCR when a document is attached. With no document the job stays status-only.",
  stream: "Status only. ingest stays false.",
  rag: "Writes this project's index (memory, fs, or postgres). Requires the rag scope.",
};

export type CoreJob = {
  job_id: string;
  project_id: string;
  type: string;
  status: string;
  payload?: Record<string, unknown> | null;
  webhook_url?: string | null;
  result?: Record<string, unknown> | null;
  error?: string | null;
  created_at: string;
  updated_at: string;
  /** Runs started so far; a crash or upstream outage re-queues until max_attempts. */
  attempts?: number;
  max_attempts?: number;
  next_attempt_at?: string | null;
  /** Failed after every retry. POST /v1/core/jobs/{id}/retry re-queues it. */
  dead_letter?: boolean;
  idempotency_key?: string | null;
};

export type DeadLetterList = { project_id: string | null; count: number; jobs: CoreJob[] };

export type OcrPage = { page: number; text: string };

export type OcrResult = {
  project_id: string;
  source?: string;
  filename?: string | null;
  engine: "text" | "pypdf" | "none" | string;
  live_model: boolean;
  pixel_ocr: boolean;
  pages: OcrPage[];
  message: string;
};

export type RagDocument = {
  document_id: string;
  project_id: string;
  title?: string;
  chunks?: number;
  engine?: string;
  truncated?: boolean;
  index?: string;
  created_at?: string;
};

export type RagMatch = {
  document_id: string;
  chunk_id?: string;
  title?: string;
  text: string;
  score: number;
  project_id: string;
};

export type RagQueryResult = {
  project_id: string;
  index: string;
  embed?: { engine?: string; live_model?: boolean; model?: string | null };
  reranker: string;
  reranker_model?: string | null;
  matches: RagMatch[];
  warning?: string;
};

export type StreamSource = {
  source_id: string;
  project_id: string;
  name: string;
  kind: string;
  url: string;
  status: string;
  ingest: boolean;
  engine: string | null;
  live: boolean;
  created_at?: string;
  message?: string;
};

export type GuardrailSpan = { type?: string; rule?: string; start: number; end: number };

export type GuardrailCheck = {
  project_id: string;
  engine: string;
  live_model: boolean;
  model_invoked: boolean;
  allowed: boolean;
  action: "allow" | "block" | string;
  pii: GuardrailSpan[];
  injection: GuardrailSpan[];
};

export type GuardrailCase = {
  name: string;
  expect: string;
  action: string;
  passed: boolean;
  pii: number;
  injection: number;
};

export type GuardrailEval = {
  project_id: string;
  model_key: string;
  version: string;
  block_promote: boolean;
  passed: boolean;
  evaluated_at?: string;
  engine?: string;
  model_invoked?: boolean;
  cases?: GuardrailCase[];
};

export type TritonTargetHealth = {
  target?: string;
  configured?: boolean;
  available?: boolean;
  reachable?: boolean;
  live?: boolean;
  serving?: boolean;
  engine?: string;
  message?: string;
};

export type ServingSetting = {
  name: string;
  configured: boolean;
};

export type InferenceHealth = {
  triton: {
    live: boolean;
    serving: boolean;
    engine: string;
    message?: string;
    vision?: TritonTargetHealth;
    face?: TritonTargetHealth;
  };
  llm: {
    backend?: string | null;
    configured: boolean;
    available: boolean;
    reachable?: boolean;
    engine: string;
    live_model?: boolean;
    message?: string;
  };
  settings?: ServingSetting[];
  note?: string;
};

export function normalizeJobType(raw: string): CoreJobType {
  const value = raw.trim().toLowerCase().replace(/-/g, "_");
  if (value === "batch_ocr" || value === "ocr_batch") return "ocr";
  if (value === "rag_ingest") return "rag";
  if ((CORE_JOB_TYPES as readonly string[]).includes(value)) return value as CoreJobType;
  throw new Error("type must be train, video, ocr, stream, or rag");
}

export function parsePayloadObject(text: string): Record<string, unknown> {
  const trimmed = text.trim();
  if (!trimmed) return {};
  let parsed: unknown;
  try {
    parsed = JSON.parse(trimmed);
  } catch {
    throw new Error("payload must be a JSON object");
  }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
    throw new Error("payload must be a JSON object");
  }
  return parsed as Record<string, unknown>;
}

export function coreJobBody(type: string, payloadJson: string, webhook: string) {
  const body: { type: CoreJobType; payload: Record<string, unknown>; webhook_url?: string } = {
    type: normalizeJobType(type),
    payload: parsePayloadObject(payloadJson),
  };
  const hook = webhook.trim();
  if (hook) body.webhook_url = hook;
  return body;
}

/** A fresh Idempotency-Key: a retried submit with the same key returns the original job. */
export function newIdempotencyKey(random: () => string = () => crypto.randomUUID()): string {
  return `console-${random()}`;
}

const IDEMPOTENCY_KEY = /^[A-Za-z0-9._:-]{1,128}$/;

/** Headers for POST /v1/core/jobs. An empty key sends none; an invalid one throws before the call. */
export function idempotencyHeaders(key: string): Record<string, string> {
  const trimmed = key.trim();
  if (!trimmed) return {};
  if (!IDEMPOTENCY_KEY.test(trimmed)) {
    throw new Error("Idempotency-Key must be 1-128 characters of letters, digits, . _ : -");
  }
  return { "Idempotency-Key": trimmed };
}

/** "2 of 3" once a job has run; empty before the first run or on an older BFF. */
export function attemptsLabel(job: Pick<CoreJob, "attempts" | "max_attempts">): string {
  if (!job.attempts) return "";
  return job.max_attempts ? `${job.attempts} of ${job.max_attempts}` : String(job.attempts);
}

/** Only a failed job can be retried (the BFF answers 409 otherwise). */
export function canRetryJob(job: Pick<CoreJob, "status"> | null | undefined): boolean {
  return job?.status === "failed";
}

export function isTerminalJob(status: string): boolean {
  return (TERMINAL_JOB_STATUSES as readonly string[]).includes(status);
}

export function rememberJobId(ids: string[], id: string, limit = 20): string[] {
  const trimmed = id.trim();
  if (!trimmed) return ids;
  return [trimmed, ...ids.filter((item) => item !== trimmed)].slice(0, limit);
}

export function readWatchedJobIds(raw: string | null): string[] {
  if (!raw) return [];
  try {
    const parsed = JSON.parse(raw) as unknown;
    if (!Array.isArray(parsed)) return [];
    return parsed.filter((item): item is string => typeof item === "string" && item.trim().length > 0);
  } catch {
    return [];
  }
}

export async function followJob(
  load: (jobId: string) => Promise<CoreJob>,
  jobId: string,
  onUpdate: (job: CoreJob) => void,
  wait: (ms: number) => Promise<void> = (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
  attempts = 12,
): Promise<CoreJob> {
  let latest: CoreJob | null = null;
  for (let attempt = 0; attempt < attempts; attempt += 1) {
    latest = await load(jobId);
    onUpdate(latest);
    if (isTerminalJob(latest.status)) return latest;
    if (attempt < attempts - 1) await wait(400);
  }
  if (!latest) throw new Error("Job did not return");
  return latest;
}

export function ocrDocumentBody(input: { text: string; url: string }): { text: string } | { url: string } {
  const text = input.text.trim();
  const url = input.url.trim();
  if (text && url) throw new Error("Send text or a url");
  if (text) return { text };
  if (url) return { url };
  throw new Error("Send text, a url, or a file");
}

export function ocrBatchBody(texts: string[], webhook: string) {
  const documents = texts.map((item) => item.trim()).filter(Boolean).map((text) => ({ text }));
  if (!documents.length) throw new Error("documents must be a non-empty list");
  const body: { documents: { text: string }[]; webhook_url?: string } = { documents };
  const hook = webhook.trim();
  if (hook) body.webhook_url = hook;
  return body;
}

export function ragDocumentBody(title: string, text: string) {
  if (!text.trim()) throw new Error("text is required");
  return { title: title.trim(), text };
}

export function ragQueryBody(query: string, topK: number) {
  if (!query.trim()) throw new Error("query is required");
  if (!Number.isInteger(topK) || topK < 1 || topK > 20) {
    throw new Error("top_k must be an integer from 1 to 20");
  }
  return { query: query.trim(), top_k: topK };
}

export function ragIngestBody(docs: { title: string; text: string }[], webhook: string) {
  const documents = docs
    .map((doc) => ({ title: doc.title.trim(), text: doc.text }))
    .filter((doc) => doc.text.trim());
  if (!documents.length) throw new Error("documents must be a non-empty list");
  const body: { documents: { title: string; text: string }[]; webhook_url?: string } = { documents };
  const hook = webhook.trim();
  if (hook) body.webhook_url = hook;
  return body;
}

export function streamSourceBody(name: string, kind: string, url: string) {
  if (!(STREAM_KINDS as readonly string[]).includes(kind)) {
    throw new Error("kind must be rtsp, webrtc, or audio");
  }
  if (!name.trim()) throw new Error("name is required");
  if (!url.trim()) throw new Error("url is required");
  return { name: name.trim(), kind, url: url.trim() };
}

export function guardrailCheckBody(text: string) {
  if (!text.trim()) throw new Error("text is required");
  return { text };
}

export function guardrailEvalBody(modelKey: string, version: string, blockPromote: boolean) {
  if (!modelKey.trim() || !version.trim()) throw new Error("model_key and version are required");
  return {
    model_key: modelKey.trim(),
    version: version.trim(),
    block_promote: blockPromote,
  };
}

export function chatForwardBody(model: string, prompt: string) {
  if (!prompt.trim()) throw new Error("prompt is required");
  const body: { model?: string; messages: { role: string; content: string }[] } = {
    messages: [{ role: "user", content: prompt }],
  };
  if (model.trim()) body.model = model.trim();
  return body;
}

export function adapterFacts(health: InferenceHealth | null) {
  return {
    tritonLive: health?.triton.live === true,
    tritonServing: health?.triton.serving === true,
    inferOffered: TRITON_INFER_OFFERED,
    llmAvailable: health?.llm.available === true,
    llmConfigured: health?.llm.configured === true,
  };
}

export function servingConfigRows(health: InferenceHealth | null): { name: ServingEnvName; configured: boolean | null }[] {
  if (!health) {
    return SERVING_ENV_NAMES.map((name) => ({ name, configured: null }));
  }
  const reported = new Map((health.settings ?? []).map((row) => [row.name, row.configured === true]));
  return SERVING_ENV_NAMES.map((name) => ({ name, configured: reported.get(name) === true }));
}
