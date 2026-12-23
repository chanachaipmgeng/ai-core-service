import { describe, expect, it } from "vitest";
import { CONSOLE_PANELS } from "../services/catalog";
import { SHELL_NAV, TRITON_SHELL_STATUS, shellLabel, shellPath } from "./nav";

describe("shell nav", () => {
  it("lists every catalog panel once", () => {
    const ids = SHELL_NAV.flatMap((group) => group.items.map((item) => item.id));
    expect(new Set(ids).size).toBe(ids.length);
    expect([...ids].sort()).toEqual(CONSOLE_PANELS.map((panel) => panel.id).sort());
  });

  it("uses operator labels and catalog paths", () => {
    expect(shellLabel("projects")).toBe("Projects / Keys");
    expect(shellLabel("providerKeys")).toBe("Provider keys");
    expect(shellPath("providerKeys")).toBe("/provider-keys");
    expect(shellLabel("media")).toBe("Datasets / Gallery");
    expect(shellLabel("usage")).toBe("Usage / GPU");
    expect(shellLabel("audit")).toBe("Audit");
    expect(shellLabel("playground")).toBe("Playground");
    expect(shellLabel("train")).toBe("Train");
    expect(shellLabel("face")).toBe("Face quality");
    expect(shellLabel("jobs")).toBe("Jobs");
    expect(shellLabel("ocr")).toBe("OCR");
    expect(shellLabel("images")).toBe("Images");
    expect(shellLabel("rag")).toBe("RAG");
    expect(shellLabel("streams")).toBe("Streams");
    expect(shellLabel("guardrails")).toBe("Guardrails");
    expect(shellLabel("adapters")).toBe("Adapters");
    expect(shellPath("media")).toBe("/media");
    expect(shellPath("projects")).toBe("/projects");
    expect(shellPath("overview")).toBe("/");
  });

  it("keeps Triton marked not live", () => {
    expect(TRITON_SHELL_STATUS).toBe("not live");
  });
});
