import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const css = readFileSync(resolve(dirname(fileURLToPath(import.meta.url)), "../styles.css"), "utf8");

function token(name: string, scope = css): string {
  const match = scope.match(new RegExp(`(?:^|[\\s{;])${name}:\\s*(#[0-9a-fA-F]{6})\\s*;`, "m"));
  expect(match, name).toBeTruthy();
  return match![1].toLowerCase();
}

describe("console theme", () => {
  it("uses VaultX Obsidian Glass dark tokens with Cyan/Violet AI Fusion accents and a light mode override", () => {
    const lightIdx = css.indexOf('html[data-theme="light"]');
    expect(lightIdx).toBeGreaterThan(0);
    const darkScope = css.slice(0, lightIdx);
    const lightScope = css.slice(lightIdx);

    expect(token("--bg-0", darkScope)).toBe("#04080f");
    expect(token("--bg-1", darkScope)).toBe("#070d14");
    expect(token("--accent", darkScope)).toBe("#06b6d4");
    expect(token("--accent-violet", darkScope)).toBe("#8b5cf6");

    expect(token("--bg-0", lightScope)).toBe("#f1f5f9");
    expect(token("--bg-1", lightScope)).toBe("#ffffff");
    expect(token("--accent", lightScope)).toBe("#0891b2");

    expect(css).toMatch(/--radius:\s*18px\s*;/);
    expect(css).toMatch(/--radius-sm:\s*12px\s*;/);
    expect(css).toContain(".sv-dual-sidebar");
    expect(css).toContain(".sv-bento-grid");
    expect(css).toContain(".sv-bento-card");
    expect(css).toContain(".sv-metric-ribbon");
  });

  it("keeps motion short on nav, panels, and status states, and honors reduced motion", () => {
    expect(css).toMatch(/--motion:\s*160ms\s*;/);
    expect(css).toContain(".shell-nav a");
    expect(css).toContain(".shell-panel");
    expect(css).toContain(".shell-state");
    expect(css).toMatch(/\.shell-state,\s*\.error,\s*\.hint/);

    const reduced = css.slice(css.indexOf("prefers-reduced-motion"));
    expect(reduced.startsWith("prefers-reduced-motion")).toBe(true);
    expect(reduced).toMatch(/animation:\s*none/);
    expect(reduced).toMatch(/transition:\s*none/);
  });
});
