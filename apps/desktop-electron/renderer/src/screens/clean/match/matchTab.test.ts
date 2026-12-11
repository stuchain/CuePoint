/** The Match area's remembered tab (D13, C218). */
import { beforeEach, describe, expect, it } from "vitest";

import { MATCH_TAB_STORAGE_KEY, loadMatchTab, saveMatchTab } from "./matchTab";

beforeEach(() => localStorage.clear());

describe("the remembered tab", () => {
  it("opens Playlists with nothing stored", () => {
    expect(loadMatchTab()).toBe("playlists");
  });

  it("remembers Past matches", () => {
    saveMatchTab("past");
    expect(loadMatchTab()).toBe("past");
  });

  it("opens Playlists for a stored review tab, which no longer exists", () => {
    localStorage.setItem(MATCH_TAB_STORAGE_KEY, "review");
    expect(loadMatchTab()).toBe("playlists");
    localStorage.setItem(MATCH_TAB_STORAGE_KEY, "review:3");
    expect(loadMatchTab()).toBe("playlists");
  });
});
