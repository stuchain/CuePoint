import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

import { GUIDE_WORDS, wordsForStep } from "./words";

/** docs/user-guide/glossary.md, the source of every definition here. */
const GLOSSARY = readFileSync(
  resolve(process.cwd(), "../../../docs/user-guide/glossary.md"),
  "utf8",
);

/** The "- **Term**: text" entry, its continuation lines joined, links reduced to their words. */
function glossaryEntry(term: string): string | null {
  const lines = GLOSSARY.split("\n");
  const start = lines.findIndex((line) => line.startsWith(`- **${term}**: `));
  if (start < 0) return null;
  const body = [lines[start].slice(`- **${term}**: `.length)];
  for (let next = start + 1; next < lines.length && /^\s+\S/.test(lines[next]); next += 1) body.push(lines[next].trim());
  return body.join(" ").replace(/\s+/g, " ").replace(/\[([^\]]+)\]\([^)]*\)/g, "$1").replace(/`/g, "");
}

describe("the guide's words", () => {
  it.each(GUIDE_WORDS.map((word) => [word.term, word.def]))("%s says what the glossary says", (term, def) => {
    expect(glossaryEntry(term)).not.toBeNull();
    expect(def).toBe(glossaryEntry(term));
  });

  it("gives step 4 two cards and every other step one at most", () => {
    expect(wordsForStep(4).map((word) => word.term)).toEqual(["To check", "Confirmed"]);
    expect(wordsForStep(1)).toHaveLength(1);
  });
});
