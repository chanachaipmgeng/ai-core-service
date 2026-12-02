import { describe, expect, it } from "vitest";
import {
  CORE_JOB_TYPES,
  JOB_TYPE_NOTES,
  SERVING_ENV_NAMES,
  SERVING_NOTE,
  SURFACE_NOTES,
  TRITON_INFER_OFFERED,
  adapterFacts,
  chatForwardBody,
  coreJobBody,
  followJob,
  guardrailEvalBody,
  normalizeJobType,
  ocrBatchBody,
  ocrDocumentBody,
  ragIngestBody,
  ragQueryBody,
  servingConfigRows,
  readWatchedJobIds,
  rememberJobId,
  streamSourceBody,
  type CoreJob,
  type InferenceHealth,
} from "./core";

function job(status: string): CoreJob {
  return {
    job_id: "job-1",
    project_id: "proj",
    type: "ocr",
    status,
    created_at: "2026-11-29T00:00:00Z",
    updated_at: "2026-11-29T00:00:00Z",
  };
}

describe("core job bodies", () => {
  it("normalizes aliases and drops an empty webhook", () => {
    expect(normalizeJobType("batch-ocr")).toBe("ocr");
    expect(normalizeJobType("rag_ingest")).toBe("rag");
    expect(coreJobBody("video", "{}", "  ")).toEqual({ type: "video", payload: {} });
    expect(coreJobBody("train", '{"datasetUri":"s3://sets/a"}', "https://hooks.example/job")).toEqual({
      type: "train",
      payload: { datasetUri: "s3://sets/a" },
      webhook_url: "https://hooks.example/job",
    });
  });

  it("rejects a payload that is not an object", () => {
    expect(() => coreJobBody("ocr", "[]", "")).toThrow(/JSON object/);
    expect(() => normalizeJobType("gallery")).toThrow(/train, video, ocr, stream, or rag/);
  });

  it("keeps a short watch list of job ids", () => {
    expect(rememberJobId(["a", "b"], "b")).toEqual(["b", "a"]);
    expect(rememberJobId(["a"], "  ")).toEqual(["a"]);
    expect(readWatchedJobIds(null)).toEqual([]);
    expect(readWatchedJobIds("[\"job-1\", 2]")).toEqual(["job-1"]);
    expect(readWatchedJobIds("nope")).toEqual([]);
  });

  it("stops polling once the job is terminal", async () => {
    const seen: string[] = [];
    const statuses = ["queued", "running", "succeeded"];
    const done = await followJob(
      async () => job(statuses[seen.length] ?? "succeeded"),
      "job-1",
      (row) => seen.push(row.status),
      async () => {},
    );
    expect(seen).toEqual(["queued", "running", "succeeded"]);
    expect(done.status).toBe("succeeded");
  });
});

describe("document, retrieval, stream, and guardrail bodies", () => {
  it("builds one OCR document or a batch", () => {
    expect(ocrDocumentBody({ text: "hello", url: "" })).toEqual({ text: "hello" });
    expect(ocrDocumentBody({ text: "", url: "https://files.example/a.pdf" })).toEqual({
      url: "https://files.example/a.pdf",
    });
    expect(() => ocrDocumentBody({ text: "a", url: "https://files.example/a.pdf" })).toThrow(/text or a url/);
    expect(ocrBatchBody([" one ", "", "two"], "")).toEqual({
      documents: [{ text: "one" }, { text: "two" }],
    });
  });

  it("builds RAG ingest and a bounded query", () => {
    expect(ragIngestBody([{ title: "Dock", text: "boxes" }], "")).toEqual({
      documents: [{ title: "Dock", text: "boxes" }],
    });
    expect(ragQueryBody("boxes", 5)).toEqual({ query: "boxes", top_k: 5 });
    expect(() => ragQueryBody("boxes", 0)).toThrow(/top_k/);
  });

  it("registers a stream source without claiming ingest", () => {
    expect(streamSourceBody("gate", "rtsp", "rtsp://camera.example/live")).toEqual({
      name: "gate",
      kind: "rtsp",
      url: "rtsp://camera.example/live",
    });
    expect(SURFACE_NOTES.stream).toContain("ingest=false");
    expect(() => streamSourceBody("gate", "cctv", "rtsp://camera.example/live")).toThrow(/kind/);
  });

  it("stores a promote eval for a model version", () => {
    expect(guardrailEvalBody("people", "3", true)).toEqual({
      model_key: "people",
      version: "3",
      block_promote: true,
    });
    expect(SURFACE_NOTES.guardrails).toContain("model_invoked is false");
  });
});

describe("inference adapter facts", () => {
  it("never offers Triton infer, including when a probe looks healthy", () => {
    const health: InferenceHealth = {
      triton: {
        live: true,
        serving: true,
        engine: "stub",
        message: "probed",
        vision: { available: true, live: false },
        face: { available: false, live: false },
      },
      llm: { backend: null, configured: false, available: false, engine: "stub", message: "unset" },
    };
    expect(TRITON_INFER_OFFERED).toBe(false);
    expect(adapterFacts(health).inferOffered).toBe(false);
    expect(adapterFacts(health).llmAvailable).toBe(false);
    expect(adapterFacts(null).tritonLive).toBe(false);
    expect(chatForwardBody("demo", "hello")).toEqual({
      model: "demo",
      messages: [{ role: "user", content: "hello" }],
    });
  });

  it("describes every job type the queue accepts", () => {
    expect(Object.keys(JOB_TYPE_NOTES).sort()).toEqual([...CORE_JOB_TYPES].sort());
    expect(JOB_TYPE_NOTES.video).toContain("Status only");
    expect(SURFACE_NOTES.ocr).toContain("pixel_ocr=true");
    expect(SURFACE_NOTES.ocr).toContain("RapidOCR");
    expect(SURFACE_NOTES.ocr).toContain("no text layer");
    expect(SURFACE_NOTES.rag).toContain("project_id");
    expect(SURFACE_NOTES.rag).toContain("postgres");
  });

  it("shows the same serving names as configured or not, and does not offer a try", () => {
    expect([...SERVING_ENV_NAMES]).toEqual(["TRITON_URL", "VLLM_URL", "TGI_URL", "LLM_MODEL_ID"]);
    expect(SERVING_NOTE).toContain("Health is a probe");
    expect(SERVING_NOTE).toContain("Triton infer stays 503");
    expect(SURFACE_NOTES.adapters).toBe(SERVING_NOTE);
    expect(servingConfigRows(null).map((row) => row.configured)).toEqual([null, null, null, null]);
    const health: InferenceHealth = {
      triton: { live: false, serving: false, engine: "stub" },
      llm: { configured: false, available: false, engine: "stub" },
      note: SERVING_NOTE,
      settings: [
        { name: "TRITON_URL", configured: true },
        { name: "VLLM_URL", configured: false },
        { name: "TGI_URL", configured: false },
        { name: "LLM_MODEL_ID", configured: true },
      ],
    };
    expect(servingConfigRows(health)).toEqual([
      { name: "TRITON_URL", configured: true },
      { name: "VLLM_URL", configured: false },
      { name: "TGI_URL", configured: false },
      { name: "LLM_MODEL_ID", configured: true },
    ]);
  });
});

describe("job retry, dead letter, and Idempotency-Key", () => {
  it("makes a console key and sends it only when valid", async () => {
    const { newIdempotencyKey, idempotencyHeaders } = await import("./core");
    expect(newIdempotencyKey(() => "abc")).toBe("console-abc");
    expect(idempotencyHeaders("  k-1:2.3 ")).toEqual({ "Idempotency-Key": "k-1:2.3" });
    expect(idempotencyHeaders("")).toEqual({});
    expect(() => idempotencyHeaders("has space")).toThrow(/Idempotency-Key/);
    expect(() => idempotencyHeaders("x".repeat(129))).toThrow();
  });

  it("labels attempts and offers retry only for failed jobs", async () => {
    const { attemptsLabel, canRetryJob } = await import("./core");
    expect(attemptsLabel({ attempts: 2, max_attempts: 3 })).toBe("2 of 3");
    expect(attemptsLabel({ attempts: 0, max_attempts: 3 })).toBe("");
    expect(attemptsLabel({})).toBe("");
    expect(canRetryJob({ status: "failed" })).toBe(true);
    expect(canRetryJob({ status: "succeeded" })).toBe(false);
    expect(canRetryJob({ status: "queued" })).toBe(false);
    expect(canRetryJob(null)).toBe(false);
  });
});
