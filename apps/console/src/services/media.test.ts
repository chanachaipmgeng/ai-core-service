import { describe, expect, it } from "vitest";
import { LAB_GALLERY_KEY, LAB_GALLERY_NOTE, MEDIA_BOUNDARY, MEDIA_KINDS } from "./media";

describe("ops media boundary", () => {
  it("keeps the browser lab gallery off the product source of truth", () => {
    expect(MEDIA_KINDS).toEqual(["dataset", "gallery", "generated"]);
    expect(LAB_GALLERY_KEY).toBe("ai-core-face-gallery-v1");
    expect(MEDIA_BOUNDARY).toMatch(/not the product face gallery/i);
    expect(MEDIA_BOUNDARY).toMatch(/stays in this browser/i);
    expect(LAB_GALLERY_NOTE).toMatch(/not uploaded/i);
    expect(LAB_GALLERY_NOTE).toMatch(/not the product enroll database/i);
  });
});
