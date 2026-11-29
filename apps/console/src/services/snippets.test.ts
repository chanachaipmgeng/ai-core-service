import { describe, expect, it } from "vitest";
import { buildSnippets, doorUrl, snippetOrigin } from "./snippets";

describe("lab snippets", () => {
  it("targets the BFF door with the form's current JSON", () => {
    const call = {
      id: "generate",
      label: "Generate",
      origin: "http://127.0.0.1:8093",
      process: "gateway" as const,
      method: "POST" as const,
      path: "/v1/llm/generate",
      json: {
        messages: [{ role: "user", content: "Say hello" }],
        mode: "light",
        maxOutputTokens: 256,
      },
    };
    const snippets = buildSnippets(call);
    const url = doorUrl(call);
    expect(url).toBe("http://127.0.0.1:8093/v1/core/gateway/v1/llm/generate");
    expect(snippets.curl).toContain(url);
    expect(snippets.curl).toContain("Say hello");
    expect(snippets.python).toContain("Say hello");
    expect(snippets.javascript).toContain("Say hello");
    expect(snippets.curl).toContain("X-API-Key");
    expect(snippets.python).toContain("CORE_API_KEY");
    expect(snippets.javascript).toContain("CORE_API_KEY");
  });

  it("puts face threshold and vision confidence into multipart samples", () => {
    const face = buildSnippets({
      id: "compare",
      label: "Compare",
      origin: "",
      process: "face",
      method: "POST",
      path: "/v1/vision/face/compare",
      json: { embeddingA: [0.1], embeddingB: [0.2], threshold: 0.55 },
    });
    expect(doorUrl({ origin: "", process: "face", path: "/v1/vision/face/compare" })).toBe(
      "http://127.0.0.1:8093/v1/core/face/v1/vision/face/compare",
    );
    expect(snippetOrigin("")).toBe("http://127.0.0.1:8093");
    expect(face.curl).toContain("0.55");
    expect(face.python).toContain("0.55");
    expect(face.javascript).toContain("0.55");

    const vision = buildSnippets({
      id: "detect",
      label: "Detect",
      origin: "http://localhost:8093",
      process: "vision",
      method: "POST",
      path: "/v1/vision/detect",
      form: [
        { name: "file", value: "frame.jpg", file: true },
        { name: "modelId", value: "yolov8n" },
        { name: "confidence", value: "0.35" },
      ],
    });
    expect(vision.curl).toContain("/v1/core/vision/v1/vision/detect");
    expect(vision.curl).toContain("confidence=0.35");
    expect(vision.curl).toContain("modelId=yolov8n");
    expect(vision.python).toContain("0.35");
    expect(vision.javascript).toContain("0.35");
    expect(vision.javascript).toContain("frame.jpg");
  });

  it("keeps BFF-native routes on the management origin", () => {
    const call = {
      id: "ocr",
      label: "Read one",
      origin: "http://127.0.0.1:8093",
      process: "bff" as const,
      method: "POST" as const,
      path: "/v1/core/ocr",
      json: { text: "dock" },
    };
    expect(doorUrl(call)).toBe("http://127.0.0.1:8093/v1/core/ocr");
    expect(buildSnippets(call).curl).toContain("/v1/core/ocr");
    expect(buildSnippets(call).curl).not.toContain("/v1/core/bff");
    expect(buildSnippets(call).python).toContain("dock");
  });
});
