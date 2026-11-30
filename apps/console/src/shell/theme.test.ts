import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const css = readFileSync(resolve(dirname(fileURLToPath(import.meta.url)), "../styles.css"), "utf8");

function token(name: string): string {
  const match = css.match(new RegExp(`(?:^|[\\s{])${name}:\\s*(#[0-9a-fA-F]{6})\\s*;`, "m"));
  expect(match, name).toBeTruthy();
  return match![1].toLowerCase();
}

/** Warm means the red channel leads green, and green leads blue. */
function isWarm(color: string): boolean {
  const value = Number.parseInt(color.slice(1), 16);
  const red = (value >> 16) & 255;
  const green = (value >> 8) & 255;
  const blue = value & 255;
  return red >= green && green >= blue && red > blue;
}

describe("console theme", () => {
  it("uses a warm paper background and one soft accent", () => {
    const paper = token("--color-paper");
    const panel = token("--color-panel");
    const accent = token("--color-accent");
    const soft = token("--color-accent-soft");

    expect(paper).toBe("#f6f1e8");
    expect(panel).toBe("#fffdf8");
    expect(accent).toBe("#8d4d36");
    expect(soft).toBe("#f8ebe3");
    expect(isWarm(paper)).toBe(true);
    expect(isWarm(panel)).toBe(true);
    expect(isWarm(accent)).toBe(true);
    expect(isWarm(soft)).toBe(true);

    expect(token("--bg-0")).toBe(paper);
    expect(token("--bg-1")).toBe(panel);
    expect(token("--accent")).toBe(accent);
    expect(token("--accent-deep")).toBe(accent);
    expect(token("--accent-warm")).toBe(accent);
    expect(token("--glow")).toBe(soft);
    expect(css).toMatch(/--radius:\s*16px\s*;/);
    expect(css).toMatch(/--radius-sm:\s*12px\s*;/);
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
