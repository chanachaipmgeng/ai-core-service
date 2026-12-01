import { describe, expect, it } from "vitest";
import { copyTargets } from "./copy";
import type { ProjectRow } from "./ops";

const row = (projectId: string, source: "store" | "env"): ProjectRow => ({
  projectId,
  name: projectId,
  rateLimitPerMin: 1,
  tokenQuota: 1,
  createdAt: null,
  source,
});

describe("copy targets", () => {
  const projects = [row("a", "store"), row("b", "store"), row("env", "env")];

  it("never offers the source project", () => {
    expect(copyTargets(projects, "a", "rag").map((p) => p.projectId)).toEqual(["b", "env"]);
  });

  it("offers only ops-store projects for media", () => {
    expect(copyTargets(projects, "a", "media").map((p) => p.projectId)).toEqual(["b"]);
  });
});
