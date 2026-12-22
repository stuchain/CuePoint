import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

/** `main.ts` cannot be imported without starting the app, so its wiring is read as text. */
const main = readFileSync(path.join(__dirname, "main.ts"), "utf8");

/** The text from `start` up to the next `end` after it. */
function section(start: string, end: string): string {
  const from = main.indexOf(start);
  expect(from).toBeGreaterThan(-1);
  return main.slice(from, main.indexOf(end, from));
}

describe("a Play that was overtaken (Q3 review)", () => {
  it("is dropped quietly when its lookup fails too", () => {
    const handler = section('"player:playView",', "\n  /**");
    expect(handler.slice(handler.indexOf("} catch (error) {"))).toContain("!playRequests.isCurrent(ticket)");
  });
});

describe("closing the recovery page (Y4 review)", () => {
  it("ends the sign-in renewal when no main window is left", () => {
    const closed = section("recoveryWindow = win;", "setWindowOpenHandler");
    expect(closed).toMatch(/if \(mainWindow === null\) beatportSignIn\?\.dispose\(\);/);
  });
});
