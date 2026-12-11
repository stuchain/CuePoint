import { describe, expect, it } from "vitest";

import { EMPTY_GUIDE, parseGuideData } from "./guideData";

describe("what the guide remembers", () => {
  it("is empty when nothing is stored or the text is not JSON", () => {
    expect(parseGuideData(null)).toEqual(EMPTY_GUIDE);
    expect(parseGuideData("not json")).toEqual(EMPTY_GUIDE);
    expect(parseGuideData("[1,2]")).toEqual(EMPTY_GUIDE);
    expect(parseGuideData("7")).toEqual(EMPTY_GUIDE);
  });

  it("reads the skipped steps, the chosen playlist, the seen flag, the sync and the done flag", () => {
    const stored = JSON.stringify({ skipped: ["sign-in", "sync"], playlist: 12, seen: true, synced: 22, hidden: true, done: true });
    expect(parseGuideData(stored)).toEqual({
      skipped: ["sign-in", "sync"],
      playlist: 12,
      seen: true,
      synced: 22,
      hidden: true,
      done: true,
    });
  });

  it("never reads Import as skipped, and drops a step it does not know", () => {
    const stored = JSON.stringify({ skipped: ["import", "nonsense", "match"] });
    expect(parseGuideData(stored).skipped).toEqual(["match"]);
  });

  it("drops a value of the wrong kind rather than trusting it", () => {
    const stored = JSON.stringify({ playlist: "7", seen: "yes", synced: -3, hidden: 1, done: "true", skipped: "all" });
    expect(parseGuideData(stored)).toEqual(EMPTY_GUIDE);
  });
});
