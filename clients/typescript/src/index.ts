/** Minimal fetch client stub for ai-core-service (gateway + face + vision + registry). */

export type LlmMessage = { role: "user" | "assistant" | "model" | "system"; content: string };

export type GenerateOptions = {
  system?: string;
  mode?: "answer" | "light";
  temperature?: number;
  maxOutputTokens?: number;
  model?: string;
};

export type FaceBBox = { x: number; y: number; width: number; height: number; score: number };

export type VisionDetection = {
  bbox: [number, number, number, number] | number[];
  confidence: number;
  label: string;
  classId: number;
  trackId?: number;
};

export type ModelSummary = {
  modelKey: string;
  currentVersion: string;
  versionCount: number;
};

export type TrainJob = {
  jobId: string;
  status: "queued" | "running" | "completed" | "failed" | "cancelled";
  modelKey?: string;
  metrics?: Record<string, unknown>;
  logs?: string[];
  history?: Array<{ epoch: number; loss?: number | null; accuracy?: number | null }>;
  /** 1 for the first run; each retry, restart recovery, or resume adds one. */
  attempts?: number;
  maxAttempts?: number | null;
  /** last.pt the latest attempt continued from. */
  resumedFrom?: string | null;
  error?: string | null;
};

/** Offline candidate-vs-production comparison (ADR-024). */
export type ModelComparison = {
  compareId: string;
  modelKey: string;
  candidateVersion: string;
  baselineVersion: string;
  metric: "mAP50-95" | "mAP50";
  tolerance: number;
  datasetUri?: string | null;
  imgsz?: number;
  status: "queued" | "running" | "completed" | "failed";
  candidateScore?: number | null;
  baselineScore?: number | null;
  delta?: number | null;
  passed?: boolean | null;
  engine: string;
  /** True when scores come from stored metrics or a hash, not a val run. */
  synthetic?: boolean;
  error?: string | null;
  createdAt?: string | null;
  updatedAt?: string | null;
};

/** A BFF job (POST /v1/core/jobs). */
export type CoreJob = {
  job_id: string;
  project_id: string;
  type: string;
  status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
  payload?: Record<string, unknown>;
  webhook_url?: string | null;
  result?: Record<string, unknown> | null;
  error?: string | null;
  created_at: string;
  updated_at: string;
  attempts?: number;
  max_attempts?: number;
  next_attempt_at?: string | null;
  dead_letter?: boolean;
  idempotency_key?: string | null;
};

const TERMINAL_JOB_STATUSES = new Set(["succeeded", "failed", "cancelled"]);

export class AiCoreClient {
  private readonly faceBaseUrl: string;
  private readonly visionBaseUrl: string;
  private readonly registryBaseUrl: string;
  private readonly mgmtBaseUrl: string;

  constructor(
    private readonly baseUrl: string,
    private readonly apiKey: string,
    opts: { faceBaseUrl?: string; visionBaseUrl?: string; registryBaseUrl?: string; mgmtBaseUrl?: string } = {},
  ) {
    this.faceBaseUrl = (opts.faceBaseUrl ?? baseUrl).replace(/\/$/, "");
    this.visionBaseUrl = (opts.visionBaseUrl ?? baseUrl).replace(/\/$/, "");
    this.registryBaseUrl = (opts.registryBaseUrl ?? baseUrl).replace(/\/$/, "");
    this.mgmtBaseUrl = (opts.mgmtBaseUrl ?? baseUrl).replace(/\/$/, "");
  }

  private headers(extra?: Record<string, string>): HeadersInit {
    return {
      "X-API-Key": this.apiKey,
      "Content-Type": "application/json",
      ...extra,
    };
  }

  async health(): Promise<{ status: string }> {
    const res = await fetch(`${this.baseUrl.replace(/\/$/, "")}/health`);
    if (!res.ok) throw new Error(`health ${res.status}`);
    return res.json();
  }

  async generate(
    messages: LlmMessage[],
    opts: GenerateOptions = {},
  ): Promise<{ text: string; model: string; provider: string }> {
    const res = await fetch(`${this.baseUrl.replace(/\/$/, "")}/v1/llm/generate`, {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify({
        messages,
        system: opts.system,
        mode: opts.mode ?? "answer",
        temperature: opts.temperature ?? 0.2,
        maxOutputTokens: opts.maxOutputTokens ?? 1024,
        model: opts.model,
      }),
    });
    if (!res.ok) throw new Error(`generate ${res.status}: ${await res.text()}`);
    return res.json();
  }

  async generateImage(
    prompt: string,
    opts: {
      aspectRatio?: string;
      imageSize?: string;
      background?: "auto" | "opaque" | "transparent";
      thinkingLevel?: "minimal" | "medium" | "high";
      store?: boolean;
      label?: string;
      filename?: string;
    } = {},
  ): Promise<Record<string, unknown>> {
    const res = await fetch(`${this.mgmtBaseUrl.replace(/\/$/, "")}/v1/core/images/generate`, {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify({
        prompt,
        aspectRatio: opts.aspectRatio,
        imageSize: opts.imageSize ?? "1K",
        background: opts.background ?? "auto",
        thinkingLevel: opts.thinkingLevel ?? "medium",
        store: opts.store ?? true,
        label: opts.label ?? "",
        filename: opts.filename,
      }),
    });
    if (!res.ok) throw new Error(`generateImage ${res.status}: ${await res.text()}`);
    return res.json();
  }

  async embed(
    texts: string[],
    taskType: "RETRIEVAL_DOCUMENT" | "RETRIEVAL_QUERY" = "RETRIEVAL_DOCUMENT",
  ): Promise<{ vectors: number[][]; dims: number; model: string; provider: string }> {
    const res = await fetch(`${this.baseUrl.replace(/\/$/, "")}/v1/embeddings`, {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify({ texts, taskType }),
    });
    if (!res.ok) throw new Error(`embed ${res.status}: ${await res.text()}`);
    return res.json();
  }

  async tts(
    text: string,
    opts: { locale?: string; provider?: "gemini" | "elevenlabs"; voiceId?: string } = {},
  ): Promise<{ audio: ArrayBuffer; provider: string; contentType: string }> {
    const res = await fetch(`${this.baseUrl.replace(/\/$/, "")}/v1/tts`, {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify({
        text,
        locale: opts.locale ?? "en",
        provider: opts.provider,
        voiceId: opts.voiceId,
      }),
    });
    if (!res.ok) throw new Error(`tts ${res.status}: ${await res.text()}`);
    return {
      audio: await res.arrayBuffer(),
      provider: res.headers.get("X-TTS-Provider") ?? "",
      contentType: res.headers.get("Content-Type") ?? "application/octet-stream",
    };
  }

  async stt(
    file: Blob,
    opts: { language?: "en" | "th"; provider?: "auto" | "gemini" | "whisper"; filename?: string } = {},
  ): Promise<{ text: string; provider: string; model?: string; language?: string }> {
    const form = new FormData();
    form.append("file", file, opts.filename ?? "audio.webm");
    if (opts.language) form.append("language", opts.language);
    form.append("provider", opts.provider ?? "auto");
    const res = await fetch(`${this.baseUrl.replace(/\/$/, "")}/v1/stt`, {
      method: "POST",
      headers: { "X-API-Key": this.apiKey },
      body: form,
    });
    if (!res.ok) throw new Error(`stt ${res.status}: ${await res.text()}`);
    return res.json();
  }

  async faceDetect(
    file: Blob,
    opts: { filename?: string } = {},
  ): Promise<{ width: number; height: number; faces: FaceBBox[] }> {
    const form = new FormData();
    form.append("file", file, opts.filename ?? "frame.jpg");
    const res = await fetch(`${this.faceBaseUrl}/v1/vision/face/detect`, {
      method: "POST",
      headers: { "X-API-Key": this.apiKey },
      body: form,
    });
    if (!res.ok) throw new Error(`faceDetect ${res.status}: ${await res.text()}`);
    return res.json();
  }

  async faceEmbed(
    file: Blob,
    opts: { filename?: string; maxFaces?: number; preCropped?: boolean } = {},
  ): Promise<{
    modelVersion: string;
    faces: Array<{ bbox: FaceBBox; embedding: number[]; score?: number }>;
  }> {
    const form = new FormData();
    form.append("file", file, opts.filename ?? "frame.jpg");
    form.append("maxFaces", String(opts.maxFaces ?? 1));
    form.append("preCropped", opts.preCropped ? "true" : "false");
    const res = await fetch(`${this.faceBaseUrl}/v1/vision/face/embed`, {
      method: "POST",
      headers: { "X-API-Key": this.apiKey },
      body: form,
    });
    if (!res.ok) throw new Error(`faceEmbed ${res.status}: ${await res.text()}`);
    return res.json();
  }

  async faceQuality(
    file: Blob,
    opts: { filename?: string; angle?: string } = {},
  ): Promise<{ ok: boolean; reason?: string; scores: Record<string, unknown> }> {
    const form = new FormData();
    form.append("file", file, opts.filename ?? "frame.jpg");
    if (opts.angle) form.append("angle", opts.angle);
    const res = await fetch(`${this.faceBaseUrl}/v1/vision/face/quality`, {
      method: "POST",
      headers: { "X-API-Key": this.apiKey },
      body: form,
    });
    if (!res.ok) throw new Error(`faceQuality ${res.status}: ${await res.text()}`);
    return res.json();
  }

  async faceLiveness(
    files: Blob[],
  ): Promise<{ passed: boolean; reason?: string; scores: Record<string, unknown> }> {
    const form = new FormData();
    files.forEach((f, i) => form.append("files", f, `f${i}.jpg`));
    const res = await fetch(`${this.faceBaseUrl}/v1/vision/face/liveness`, {
      method: "POST",
      headers: { "X-API-Key": this.apiKey },
      body: form,
    });
    if (!res.ok) throw new Error(`faceLiveness ${res.status}: ${await res.text()}`);
    return res.json();
  }

  async faceCompare(
    embeddingA: number[],
    embeddingB: number[],
    threshold = 0.4,
  ): Promise<{ match: boolean; distance: number; similarity: number; threshold: number }> {
    const res = await fetch(`${this.faceBaseUrl}/v1/vision/face/compare`, {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify({ embeddingA, embeddingB, threshold }),
    });
    if (!res.ok) throw new Error(`faceCompare ${res.status}: ${await res.text()}`);
    return res.json();
  }

  async visionModels(): Promise<{
    defaultModelId: string;
    engine: string;
    models: Array<{ id: string; engine: string; path?: string; available: boolean; default: boolean }>;
  }> {
    const res = await fetch(`${this.visionBaseUrl}/v1/vision/models`, {
      headers: { "X-API-Key": this.apiKey },
    });
    if (!res.ok) throw new Error(`visionModels ${res.status}: ${await res.text()}`);
    return res.json();
  }

  async visionDetect(
    file: Blob,
    opts: {
      filename?: string;
      modelId?: string;
      confidence?: number;
      iou?: number;
      imgsz?: number;
      classes?: string;
    } = {},
  ): Promise<{ width: number; height: number; modelId: string; detections: VisionDetection[] }> {
    const form = new FormData();
    form.append("file", file, opts.filename ?? "frame.jpg");
    if (opts.modelId) form.append("modelId", opts.modelId);
    if (opts.confidence != null) form.append("confidence", String(opts.confidence));
    if (opts.iou != null) form.append("iou", String(opts.iou));
    if (opts.imgsz != null) form.append("imgsz", String(opts.imgsz));
    if (opts.classes) form.append("classes", opts.classes);
    const res = await fetch(`${this.visionBaseUrl}/v1/vision/detect`, {
      method: "POST",
      headers: { "X-API-Key": this.apiKey },
      body: form,
    });
    if (!res.ok) throw new Error(`visionDetect ${res.status}: ${await res.text()}`);
    return res.json();
  }

  async visionDetectBatch(
    files: Blob[],
    opts: { modelId?: string; confidence?: number } = {},
  ): Promise<{
    modelId: string;
    results: Array<{ width: number; height: number; modelId: string; detections: VisionDetection[] }>;
  }> {
    const form = new FormData();
    files.forEach((f, i) => form.append("files", f, `f${i}.jpg`));
    if (opts.modelId) form.append("modelId", opts.modelId);
    if (opts.confidence != null) form.append("confidence", String(opts.confidence));
    const res = await fetch(`${this.visionBaseUrl}/v1/vision/detect/batch`, {
      method: "POST",
      headers: { "X-API-Key": this.apiKey },
      body: form,
    });
    if (!res.ok) throw new Error(`visionDetectBatch ${res.status}: ${await res.text()}`);
    return res.json();
  }

  async listModels(): Promise<{ items: ModelSummary[] }> {
    const res = await fetch(`${this.registryBaseUrl}/v1/models`, {
      headers: { "X-API-Key": this.apiKey },
    });
    if (!res.ok) throw new Error(`listModels ${res.status}: ${await res.text()}`);
    return res.json();
  }

  async registerModel(body: Record<string, unknown>): Promise<Record<string, unknown>> {
    const res = await fetch(`${this.registryBaseUrl}/v1/models/register`, {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify(body),
    });
    if (!res.ok) throw new Error(`registerModel ${res.status}: ${await res.text()}`);
    return res.json();
  }

  async activateModelVersion(modelKey: string, version: string): Promise<Record<string, unknown>> {
    const res = await fetch(
      `${this.registryBaseUrl}/v1/models/${encodeURIComponent(modelKey)}/versions/${encodeURIComponent(version)}/activate`,
      { method: "POST", headers: { "X-API-Key": this.apiKey } },
    );
    if (!res.ok) throw new Error(`activateModelVersion ${res.status}: ${await res.text()}`);
    return res.json();
  }

  async createTrainJob(body: Record<string, unknown> = {}): Promise<TrainJob> {
    const res = await fetch(`${this.registryBaseUrl}/v1/train/jobs`, {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify(body),
    });
    if (!res.ok) throw new Error(`createTrainJob ${res.status}: ${await res.text()}`);
    return res.json();
  }

  async getTrainJob(jobId: string): Promise<TrainJob> {
    const res = await fetch(`${this.registryBaseUrl}/v1/train/jobs/${encodeURIComponent(jobId)}`, {
      headers: { "X-API-Key": this.apiKey },
    });
    if (!res.ok) throw new Error(`getTrainJob ${res.status}: ${await res.text()}`);
    return res.json();
  }

  async cancelTrainJob(jobId: string): Promise<TrainJob> {
    const res = await fetch(
      `${this.registryBaseUrl}/v1/train/jobs/${encodeURIComponent(jobId)}/cancel`,
      { method: "POST", headers: { "X-API-Key": this.apiKey } },
    );
    if (!res.ok) throw new Error(`cancelTrainJob ${res.status}: ${await res.text()}`);
    return res.json();
  }

  /** Re-queue a failed or cancelled job; it continues from its last.pt when one exists. */
  async resumeTrainJob(jobId: string): Promise<TrainJob> {
    const res = await fetch(
      `${this.registryBaseUrl}/v1/train/jobs/${encodeURIComponent(jobId)}/resume`,
      { method: "POST", headers: { "X-API-Key": this.apiKey } },
    );
    if (!res.ok) throw new Error(`resumeTrainJob ${res.status}: ${await res.text()}`);
    return res.json();
  }

  /** Queue an offline comparison of a candidate against production; poll getModelComparison. */
  async compareModel(
    modelKey: string,
    body: {
      candidate: string;
      baseline?: string;
      datasetUri?: string;
      metric?: "mAP50-95" | "mAP50";
      tolerance?: number;
      imgsz?: number;
    },
  ): Promise<ModelComparison> {
    const res = await fetch(
      `${this.registryBaseUrl}/v1/models/${encodeURIComponent(modelKey)}/compare`,
      { method: "POST", headers: this.headers(), body: JSON.stringify(body) },
    );
    if (!res.ok) throw new Error(`compareModel ${res.status}: ${await res.text()}`);
    return res.json();
  }

  async getModelComparison(modelKey: string, compareId: string): Promise<ModelComparison> {
    const res = await fetch(
      `${this.registryBaseUrl}/v1/models/${encodeURIComponent(modelKey)}/compare/${encodeURIComponent(compareId)}`,
      { headers: { "X-API-Key": this.apiKey } },
    );
    if (!res.ok) throw new Error(`getModelComparison ${res.status}: ${await res.text()}`);
    return res.json();
  }

  async rollbackModel(modelKey: string, version?: string): Promise<Record<string, unknown>> {
    const res = await fetch(
      `${this.registryBaseUrl}/v1/models/${encodeURIComponent(modelKey)}/rollback`,
      {
        method: "POST",
        headers: this.headers(),
        body: JSON.stringify(version ? { version } : {}),
      },
    );
    if (!res.ok) throw new Error(`rollbackModel ${res.status}: ${await res.text()}`);
    return res.json();
  }

  async listTrainWorkers(): Promise<Record<string, unknown>> {
    const res = await fetch(`${this.registryBaseUrl}/v1/train/workers`, {
      headers: { "X-API-Key": this.apiKey },
    });
    if (!res.ok) throw new Error(`listTrainWorkers ${res.status}: ${await res.text()}`);
    return res.json();
  }

  async listPlaygroundHistory(lab?: string): Promise<{ items: Array<Record<string, unknown>> }> {
    const q = lab ? `?lab=${encodeURIComponent(lab)}` : "";
    const res = await fetch(`${this.registryBaseUrl}/v1/ops/history${q}`, {
      headers: { "X-API-Key": this.apiKey },
    });
    if (!res.ok) throw new Error(`listPlaygroundHistory ${res.status}: ${await res.text()}`);
    return res.json();
  }

  async listOpsProjects(): Promise<Record<string, unknown>> {
    const res = await fetch(`${this.mgmtBaseUrl}/v1/mgmt/projects`, { headers: { "X-API-Key": this.apiKey } });
    if (!res.ok) throw new Error(`listOpsProjects ${res.status}: ${await res.text()}`);
    return res.json();
  }

  async createOpsProject(body: Record<string, unknown>): Promise<Record<string, unknown>> {
    const res = await fetch(`${this.mgmtBaseUrl}/v1/mgmt/projects`, {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify(body),
    });
    if (!res.ok) throw new Error(`createOpsProject ${res.status}: ${await res.text()}`);
    return res.json();
  }

  async issueOpsKey(projectId: string, body: Record<string, unknown>): Promise<Record<string, unknown>> {
    const res = await fetch(`${this.mgmtBaseUrl}/v1/mgmt/projects/${encodeURIComponent(projectId)}/keys`, {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify(body),
    });
    if (!res.ok) throw new Error(`issueOpsKey ${res.status}: ${await res.text()}`);
    return res.json();
  }

  async opsUsage(projectId?: string): Promise<Record<string, unknown>> {
    const q = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
    const res = await fetch(`${this.mgmtBaseUrl}/v1/mgmt/usage${q}`, { headers: { "X-API-Key": this.apiKey } });
    if (!res.ok) throw new Error(`opsUsage ${res.status}: ${await res.text()}`);
    return res.json();
  }

  async opsAudit(projectId?: string): Promise<Record<string, unknown>> {
    const q = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
    const res = await fetch(`${this.mgmtBaseUrl}/v1/mgmt/audit${q}`, { headers: { "X-API-Key": this.apiKey } });
    if (!res.ok) throw new Error(`opsAudit ${res.status}: ${await res.text()}`);
    return res.json();
  }

  async opsGpu(): Promise<Record<string, unknown>> {
    const res = await fetch(`${this.mgmtBaseUrl}/v1/mgmt/gpu`, { headers: { "X-API-Key": this.apiKey } });
    if (!res.ok) throw new Error(`opsGpu ${res.status}: ${await res.text()}`);
    return res.json();
  }

  async listOpsMedia(projectId: string, kind?: "dataset" | "gallery"): Promise<Record<string, unknown>> {
    const params = new URLSearchParams({ project_id: projectId });
    if (kind) params.set("kind", kind);
    const res = await fetch(`${this.mgmtBaseUrl}/v1/mgmt/media?${params}`, {
      headers: { "X-API-Key": this.apiKey },
    });
    if (!res.ok) throw new Error(`listOpsMedia ${res.status}: ${await res.text()}`);
    return res.json();
  }

  async uploadOpsMedia(
    projectId: string,
    kind: "dataset" | "gallery",
    file: Blob,
    filename: string,
    label = "",
  ): Promise<Record<string, unknown>> {
    const body = new FormData();
    body.set("projectId", projectId);
    body.set("kind", kind);
    body.set("label", label);
    body.set("file", file, filename);
    const res = await fetch(`${this.mgmtBaseUrl}/v1/mgmt/media`, {
      method: "POST",
      headers: { "X-API-Key": this.apiKey },
      body,
    });
    if (!res.ok) throw new Error(`uploadOpsMedia ${res.status}: ${await res.text()}`);
    return res.json();
  }

  /**
   * Queue train / video / ocr / stream / rag work on the BFF. With `idempotencyKey`, resending the
   * same body returns the original job (200) and a different body is 409, so a retry after a
   * timeout does not queue the work twice.
   */
  async createCoreJob(
    type: string,
    payload: Record<string, unknown> = {},
    opts: { webhookUrl?: string; idempotencyKey?: string } = {},
  ): Promise<CoreJob> {
    const body: Record<string, unknown> = { type, payload };
    if (opts.webhookUrl) body.webhook_url = opts.webhookUrl;
    const extra: Record<string, string> = opts.idempotencyKey ? { "Idempotency-Key": opts.idempotencyKey } : {};
    const res = await fetch(`${this.mgmtBaseUrl}/v1/core/jobs`, {
      method: "POST",
      headers: this.headers(extra),
      body: JSON.stringify(body),
    });
    if (!res.ok) throw new Error(`createCoreJob ${res.status}: ${await res.text()}`);
    return res.json();
  }

  async getCoreJob(jobId: string): Promise<CoreJob> {
    const res = await fetch(`${this.mgmtBaseUrl}/v1/core/jobs/${encodeURIComponent(jobId)}`, {
      headers: { "X-API-Key": this.apiKey },
    });
    if (!res.ok) throw new Error(`getCoreJob ${res.status}: ${await res.text()}`);
    return res.json();
  }

  /** Poll until succeeded / failed / cancelled. Rejects with the last status after `timeoutMs`. */
  async waitCoreJob(jobId: string, opts: { timeoutMs?: number; intervalMs?: number } = {}): Promise<CoreJob> {
    const deadline = Date.now() + (opts.timeoutMs ?? 120_000);
    for (;;) {
      const job = await this.getCoreJob(jobId);
      if (TERMINAL_JOB_STATUSES.has(job.status)) return job;
      if (Date.now() >= deadline) throw new Error(`job ${jobId} still ${job.status}`);
      await new Promise((resolve) => setTimeout(resolve, opts.intervalMs ?? 500));
    }
  }

  /** Re-queue a failed job (dead-lettered or not) with a fresh attempt budget. */
  async retryCoreJob(jobId: string): Promise<CoreJob> {
    const res = await fetch(`${this.mgmtBaseUrl}/v1/core/jobs/${encodeURIComponent(jobId)}/retry`, {
      method: "POST",
      headers: { "X-API-Key": this.apiKey },
    });
    if (!res.ok) throw new Error(`retryCoreJob ${res.status}: ${await res.text()}`);
    return res.json();
  }

  /** Jobs that failed after every retry. Needs a service key (CORE_API_KEYS). */
  async listDeadLetterJobs(
    projectId?: string,
    limit = 50,
  ): Promise<{ project_id: string | null; count: number; jobs: CoreJob[] }> {
    const params = new URLSearchParams({ limit: String(limit) });
    if (projectId) params.set("project_id", projectId);
    const res = await fetch(`${this.mgmtBaseUrl}/v1/mgmt/jobs/dead-letter?${params}`, {
      headers: { "X-API-Key": this.apiKey },
    });
    if (!res.ok) throw new Error(`listDeadLetterJobs ${res.status}: ${await res.text()}`);
    return res.json();
  }
}
