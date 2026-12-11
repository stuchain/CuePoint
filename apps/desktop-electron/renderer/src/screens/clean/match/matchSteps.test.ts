/** The step bar's states (F2 B). */
import { describe, expect, it } from "vitest";

import { STEP_LABELS, matchSteps } from "./matchSteps";

const states = (...args: Parameters<typeof matchSteps>) => matchSteps(...args).map((step) => step.state);

describe("matchSteps", () => {
  it("names the four steps", () => {
    expect(matchSteps("playlists", false, false).map((step) => step.label)).toEqual([
      "Pick playlists",
      "Match",
      "Check",
      "Sync and Reload Tag",
    ]);
    expect(STEP_LABELS.sync).toBe("Sync and Reload Tag");
  });

  it("is on step 1 in the playlists", () => {
    expect(states("playlists", false, false)).toEqual(["current", "todo", "todo", "todo"]);
  });

  it("is on step 2 while a match runs", () => {
    expect(states("playlists", true, false)).toEqual(["done", "current", "todo", "todo"]);
  });

  it("is on step 3 in a review", () => {
    expect(states("review", false, false)).toEqual(["done", "done", "current", "todo"]);
    expect(states("review", true, false)).toEqual(["done", "done", "current", "todo"]);
  });

  it("is on step 4 while the Sync window is open", () => {
    expect(states("review", false, true)).toEqual(["done", "done", "done", "current"]);
  });

  it("has no current step in Past matches", () => {
    expect(states("past", false, false)).toEqual(["todo", "todo", "todo", "todo"]);
    expect(states("past", true, true)).toEqual(["todo", "todo", "todo", "todo"]);
  });

  it("ignores the Sync window outside a review", () => {
    expect(states("playlists", false, true)).toEqual(["current", "todo", "todo", "todo"]);
  });
});
