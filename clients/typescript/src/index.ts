/** Minimal fetch client stub for ai-core-service (Phase 1 gateway + Phase 2 face). */

export type LlmMessage = { role: "user" | "assistant" | "model" | "system"; content: string };

export type GenerateOptions = {
  system?: string;
  mode?: "answer" | "light";
  temperature?: number;
  maxOutputTokens?: number;
  model?: string;
};

export type FaceBBox = { x: number; y: number; width: number; height: number; score: number };

export class AiCoreClient {
  private readonly faceBaseUrl: string;

  constructor(
    private readonly baseUrl: string,
    private readonly apiKey: string,
    opts: { faceBaseUrl?: string } = {},
  ) {
    this.faceBaseUrl = (opts.faceBaseUrl ?? baseUrl).replace(/\/$/, "");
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
}
