import { describe, expect, it } from "vitest";
import { directoryView, projectLabel, type DirectoryProject } from "./directory";

const acme: DirectoryProject = { projectId: "acme", name: "Acme", source: "store" };
const boot: DirectoryProject = { projectId: "boot", name: "", source: "env" };

describe("directoryView", () => {
  it("stays on loading and does not show projects early", () => {
    expect(directoryView("loading", [acme], "", "acme")).toEqual({ status: "loading" });
  });

  it("surfaces the load error", () => {
    expect(directoryView("error", [], "mgmt /v1/mgmt/projects → 503", "")).toEqual({
      status: "error",
      message: "mgmt /v1/mgmt/projects → 503",
    });
  });

  it("uses a plain message when the error text is blank", () => {
    const view = directoryView("error", [], "  ", "");
    expect(view.status).toBe("error");
    if (view.status === "error") expect(view.message).toBe("Could not load projects.");
  });

  it("is empty when the directory returns no rows", () => {
    expect(directoryView("ready", [], "", "missing")).toEqual({ status: "empty" });
  });

  it("keeps a preferred id only when that project was returned", () => {
    expect(directoryView("ready", [boot, acme], "", "acme")).toEqual({
      status: "ready",
      projects: [boot, acme],
      selectedId: "acme",
    });
  });

  it("selects the first returned project when nothing is preferred", () => {
    const view = directoryView("ready", [boot, acme], "", "gone");
    expect(view.status).toBe("ready");
    if (view.status === "ready") expect(view.selectedId).toBe("boot");
  });
});

describe("projectLabel", () => {
  it("includes the source so an environment key is not shown as a stored project", () => {
    expect(projectLabel(acme)).toBe("Acme · acme · store");
    expect(projectLabel(boot)).toBe("boot · environment");
  });
});
