/**
 * The workflows that build the website give the build GitHub's token (O1): fetch-releases.mjs reads
 * the releases, and without the token it shares the anonymous rate limit and a strict (CI) build
 * fails before the link check, or any later step, runs.
 */
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { load } from "js-yaml";
import { describe, expect, it } from "vitest";

const WORKFLOWS = join(fileURLToPath(new URL(".", import.meta.url)), "../../../../.github/workflows");

interface Step {
  name?: string;
  run?: string;
  env?: Record<string, string>;
}

describe("website workflows", () => {
  const files = readdirSync(WORKFLOWS).filter((name) => /^website.*\.ya?ml$/.test(name));

  it.each(files)("%s: every site build step has GITHUB_TOKEN", (file) => {
    const doc = load(readFileSync(join(WORKFLOWS, file), "utf8")) as { jobs: Record<string, { steps?: Step[] }> };
    const builds = Object.values(doc.jobs)
      .flatMap((job) => job.steps ?? [])
      .filter((step) => step.run?.trim() === "npm run build");
    for (const step of builds) {
      expect(step.env?.GITHUB_TOKEN, `${file}: ${step.name}`).toBeTruthy();
    }
  });

  it("the weekly link check builds the site at all", () => {
    const doc = load(readFileSync(join(WORKFLOWS, "website-links.yml"), "utf8")) as { jobs: Record<string, { steps?: Step[] }> };
    const steps = Object.values(doc.jobs).flatMap((job) => job.steps ?? []);
    expect(steps.some((step) => step.run?.trim() === "npm run build")).toBe(true);
  });
});
