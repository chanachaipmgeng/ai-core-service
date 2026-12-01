import { describe, expect, it } from "vitest";
import { exportFilename, isDatasetId, revisionOf, safeEditorUrl } from "./datasets";

describe("annotate round trip helpers", () => {
  it("accepts only stager ids", () => {
    expect(isDatasetId("0123456789ab")).toBe(true);
    expect(isDatasetId(" 0123456789ab ")).toBe(true);
    expect(isDatasetId("0123456789AB")).toBe(false);
    expect(isDatasetId("../datasets")).toBe(false);
    expect(isDatasetId("")).toBe(false);
  });

  it("reads the revision header", () => {
    expect(revisionOf("3")).toBe(3);
    expect(revisionOf(null)).toBeNull();
    expect(revisionOf("0")).toBeNull();
    expect(revisionOf("2; drop")).toBeNull();
  });

  it("names the download without a path", () => {
    expect(exportFilename('attachment; filename="dataset-abc-r2.zip"', "abc", 2)).toBe("dataset-abc-r2.zip");
    expect(exportFilename("attachment; filename*=UTF-8''dataset-abc-r2.zip", "abc", 2)).toBe("dataset-abc-r2.zip");
    expect(exportFilename('attachment; filename="../../x.zip"', "abc", 2)).toBe("x.zip");
    expect(exportFilename(null, "abc", 4)).toBe("dataset-abc-r4.zip");
    expect(exportFilename(null, "abc", null)).toBe("dataset-abc.zip");
  });

  it("links only http(s) editors", () => {
    expect(safeEditorUrl("https://cvat.example/projects/3")).toBe("https://cvat.example/projects/3");
    expect(safeEditorUrl("javascript:alert(1)")).toBeNull();
    expect(safeEditorUrl("not a url")).toBeNull();
    expect(safeEditorUrl(null)).toBeNull();
  });
});
