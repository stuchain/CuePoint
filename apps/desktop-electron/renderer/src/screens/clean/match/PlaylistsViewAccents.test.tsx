/**
 * A5: Clean's playlist filter is a plain toLowerCase().includes(): it does not fold accents
 * (the Library's search does, migration 0033) and does not normalize Unicode, so "cafe" misses
 * "Café del Mar" and an "é" typed as one code point misses a name spelled e + U+0301 (as a Mac
 * file system / some exports spell it).
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import type { ComponentProps } from "react";

import type { CleanPlaylistCounts, CleanPlaylists } from "../../../api/cuepointBridge.types";
import { PlaylistsView } from "./PlaylistsView";

type Props = ComponentProps<typeof PlaylistsView>;

const COUNTS: CleanPlaylistCounts = {
  track_count: 40, not_matched: 40, waiting: 0, accepted: 0, rejected: 0, no_match: 0, unsaved: 0, running: null,
};
const NS = { synced: false, synced_at: null };
const DATA: CleanPlaylists = {
  whole_library: { ...COUNTS, track_count: 1234 },
  playlists: [
    { id: 1, name: "Café del Mar", path: "", ...COUNTS, ...NS },
    { id: 2, name: "Beyonce\u0301 edits", path: "", ...COUNTS, ...NS },
    { id: 3, name: "Warmup", path: "", ...COUNTS, ...NS },
  ],
};

function host(): HTMLElement {
  const el = document.createElement("div");
  el.setAttribute("data-testid", "action-host");
  document.body.append(el);
  return el;
}
afterEach(() => document.querySelectorAll('[data-testid="action-host"]').forEach((n) => n.remove()));

function shownWith(filter: string): string[] {
  const props: Props = { data: DATA, onMatch: vi.fn(), onReview: vi.fn(), actionHost: host(), filter };
  const view = render(<PlaylistsView {...props} />);
  const names = DATA.playlists.map((p) => p.name).filter((name) => screen.queryAllByText(name, { exact: false }).length > 0);
  view.unmount();
  return names;
}

describe("A5: Clean playlist filter and accents", () => {
  it('"cafe" finds "Café del Mar", as the Library search would', () => {
    expect(shownWith("cafe")).toContain("Café del Mar");
  });
  it('a composed "é" finds a name spelled with a combining accent', () => {
    expect(shownWith("beyonc\u00e9")).toContain("Beyonce\u0301 edits");
  });
});

describe("bughunt A5 control", () => {
  it("the helper sees names when the filter matches plainly", () => {
    expect(shownWith("caf")).toContain("Café del Mar");
    expect(shownWith("warm")).toEqual(["Warmup"]);
  });
});
