import { describe, expect, it } from "vitest";

import {
  GUIDE_STEP_IDS,
  buildGuideSteps,
  guideDoneCount,
  isGuideDone,
  skipAllIds,
  type GuideState,
  type GuideStepId,
} from "./guideSteps";

/** A fresh install: nothing imported, nobody signed in, nothing chosen. */
const FRESH: GuideState = {
  trackCount: null,
  signedIn: false,
  chosenPlaylist: null,
  matchedInChosen: null,
  toCheckInChosen: null,
  syncedFiles: null,
  syncedAny: false,
  seenInRekordbox: false,
  skipped: new Set(),
};

const state = (patch: Partial<GuideState> = {}): GuideState => ({ ...FRESH, ...patch });

const statuses = (patch: Partial<GuideState> = {}) =>
  Object.fromEntries(buildGuideSteps(state(patch)).map((step) => [step.id, step.status])) as Record<
    GuideStepId,
    string
  >;

/** Everything done, for the rules that start from the end. */
const ALL_DONE: Partial<GuideState> = {
  trackCount: 300,
  signedIn: true,
  chosenPlaylist: 7,
  matchedInChosen: 28,
  toCheckInChosen: 0,
  syncedFiles: 22,
  seenInRekordbox: true,
};

describe("the six steps", () => {
  it("are those of the guide, in order, numbered 1 to 6", () => {
    const steps = buildGuideSteps(FRESH);
    expect(steps.map((step) => step.id)).toEqual([...GUIDE_STEP_IDS]);
    expect(steps.map((step) => step.number)).toEqual([1, 2, 3, 4, 5, 6]);
    expect(steps.map((step) => step.title)).toEqual([
      "Import your Rekordbox file",
      "Sign in to Beatport",
      "Match one playlist",
      "Check the matches",
      "Sync into your files",
      "See it in Rekordbox",
    ]);
  });

  it("says step 2 is needed to match, until it is done", () => {
    expect(buildGuideSteps(FRESH)[1]!.note).toBe("needed to match");
    expect(buildGuideSteps(state({ signedIn: true }))[1]!.note).toBeNull();
  });

  it("says it on step 2 while it is still to do later, as the mockup does, and not once skipped", () => {
    expect(buildGuideSteps(FRESH)[0]!.status).toBe("now");
    expect(buildGuideSteps(FRESH)[1]!.status).toBe("todo");
    expect(buildGuideSteps(FRESH)[1]!.note).toBe("needed to match");
    expect(buildGuideSteps(state({ trackCount: 3, skipped: new Set<GuideStepId>(["sign-in"]) }))[1]!.note).toBeNull();
  });
});

describe("when each step is done", () => {
  it("import: when the library holds a track", () => {
    expect(statuses().import).toBe("now");
    expect(statuses({ trackCount: 0 }).import).toBe("now");
    expect(statuses({ trackCount: 1 }).import).toBe("done");
    expect(buildGuideSteps(state({ trackCount: 300 }))[0]!.result).toBe("300 tracks");
  });

  it("sign in: when signed in", () => {
    expect(statuses({ trackCount: 5 })["sign-in"]).toBe("now");
    expect(statuses({ trackCount: 5, signedIn: true })["sign-in"]).toBe("done");
  });

  it("match: when the chosen playlist has at least one matched track", () => {
    const base = { trackCount: 5, signedIn: true, chosenPlaylist: 7 };
    expect(statuses({ ...base, matchedInChosen: 0 }).match).toBe("now");
    expect(statuses({ ...base, matchedInChosen: null }).match).toBe("now");
    expect(statuses({ ...base, matchedInChosen: 1 }).match).toBe("done");
  });

  it("check: when the chosen playlist has nothing left to check, once it was matched", () => {
    const base = { trackCount: 5, signedIn: true, chosenPlaylist: 7, matchedInChosen: 4 };
    expect(statuses({ ...base, toCheckInChosen: 2 }).check).toBe("now");
    expect(statuses({ ...base, toCheckInChosen: 0 }).check).toBe("done");
    // A playlist nothing was looked up in has nothing to check, and that is not a checked playlist.
    expect(statuses({ ...base, matchedInChosen: 0, toCheckInChosen: 0 }).check).not.toBe("done");
  });

  it("sync: when a sync that wrote at least one file has finished", () => {
    const base = { trackCount: 5, signedIn: true, chosenPlaylist: 7, matchedInChosen: 4, toCheckInChosen: 0 };
    expect(statuses({ ...base, syncedFiles: null }).sync).toBe("now");
    expect(statuses({ ...base, syncedFiles: 0 }).sync).toBe("now");
    expect(statuses({ ...base, syncedFiles: 22 }).sync).toBe("done");
    expect(buildGuideSteps(state({ ...base, syncedFiles: 22 }))[4]!.result).toBe("22 files");
    expect(buildGuideSteps(state({ ...base, syncedFiles: 1 }))[4]!.result).toBe("1 file");
  });

  it("sync: also when a playlist's row already says it is synced", () => {
    const base = { trackCount: 5, signedIn: true, chosenPlaylist: 7, matchedInChosen: 4, toCheckInChosen: 0 };
    expect(statuses({ ...base, syncedAny: true }).sync).toBe("done");
    expect(buildGuideSteps(state({ ...base, syncedAny: true }))[4]!.result).toBeNull();
  });

  it("see it in Rekordbox: when 'I see them in Rekordbox' was pressed", () => {
    expect(statuses({ ...ALL_DONE, seenInRekordbox: false })["rekordbox"]).toBe("now");
    expect(statuses({ ...ALL_DONE })["rekordbox"]).toBe("done");
  });
});

describe("which step is now", () => {
  it("is the first one that is not done and not skipped", () => {
    expect(statuses()).toMatchObject({ import: "now", "sign-in": "todo", match: "todo" });
    expect(statuses({ trackCount: 3 })).toMatchObject({ import: "done", "sign-in": "now", match: "todo" });
    expect(statuses({ trackCount: 3, signedIn: true })).toMatchObject({ "sign-in": "done", match: "now" });
  });

  it("passes over a skipped step", () => {
    const skipped = new Set<GuideStepId>(["sign-in", "match"]);
    const found = statuses({ trackCount: 3, skipped });
    expect(found).toMatchObject({ import: "done", "sign-in": "skipped", match: "skipped", check: "now" });
  });

  it("is one step at most, and none once everything is done or skipped", () => {
    expect(buildGuideSteps(FRESH).filter((step) => step.status === "now")).toHaveLength(1);
    const finished = buildGuideSteps(state(ALL_DONE));
    expect(finished.filter((step) => step.status === "now")).toHaveLength(0);
  });

  it("does not wait for the order: a step done early stays done", () => {
    // Signed in before importing: step 2 is ticked, step 1 is still the one to do.
    expect(statuses({ signedIn: true })).toMatchObject({ import: "now", "sign-in": "done" });
  });
});

describe("skipping", () => {
  it("never applies to Import", () => {
    const steps = buildGuideSteps(state({ skipped: new Set<GuideStepId>(["import"]) }));
    expect(steps[0]!.status).toBe("now");
    expect(steps[0]!.skippable).toBe(false);
    expect(steps[0]!.skipLabel).toBeNull();
  });

  it("applies to every other step, with its own words", () => {
    const steps = buildGuideSteps(FRESH);
    expect(steps.slice(1).every((step) => step.skippable)).toBe(true);
    expect(steps[1]!.skipNote).toBe("Without it, matching and Discover do not work.");
    expect(steps[4]!.skipLabel).toBe("Not now, keep everything in CuePoint");
  });

  it("does not undo a step that is done", () => {
    const steps = buildGuideSteps(state({ trackCount: 3, signedIn: true, skipped: new Set(["sign-in"]) }));
    expect(steps[1]!.status).toBe("done");
  });

  it("Skip all marks every step except Import", () => {
    expect(skipAllIds()).toEqual(["sign-in", "match", "check", "sync", "rekordbox"]);
    expect(skipAllIds()).not.toContain("import");
  });

  it("Skip all after an import finishes the guide", () => {
    const steps = buildGuideSteps(state({ trackCount: 300, skipped: new Set(skipAllIds()) }));
    expect(steps.map((step) => step.status)).toEqual(["done", "skipped", "skipped", "skipped", "skipped", "skipped"]);
    expect(isGuideDone(steps)).toBe(true);
  });

  it("Skip all without a library leaves Import as the step to do", () => {
    const steps = buildGuideSteps(state({ skipped: new Set(skipAllIds()) }));
    expect(steps[0]!.status).toBe("now");
    expect(isGuideDone(steps)).toBe(false);
  });
});

describe("the count", () => {
  it("is the steps done or skipped", () => {
    expect(guideDoneCount(buildGuideSteps(FRESH))).toBe(0);
    expect(guideDoneCount(buildGuideSteps(state({ trackCount: 3, signedIn: true })))).toBe(2);
    expect(guideDoneCount(buildGuideSteps(state({ trackCount: 3, skipped: new Set(["sign-in", "match"]) })))).toBe(3);
  });

  it("is 6 when the guide is done, and only then", () => {
    expect(guideDoneCount(buildGuideSteps(state(ALL_DONE)))).toBe(6);
    expect(isGuideDone(buildGuideSteps(state(ALL_DONE)))).toBe(true);
    expect(isGuideDone(buildGuideSteps(state({ ...ALL_DONE, seenInRekordbox: false })))).toBe(false);
  });
});
