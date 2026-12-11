/**
 * The key marks' legend on the Library's facts line (E1/K1, DEC-324): "8A✓ checked on Beatport,
 * 8A? from your file", shown when the view has any key.
 */
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

import type { LibraryQuickFacets, LibrarySummary } from "../../api/cuepointBridge.types";
import { LibraryHeader } from "./LibraryHeader";

const SUMMARY: LibrarySummary = {
  track_count: 40,
  playlist_count: 2,
  playlist_entry_count: 40,
  library_empty: false,
  source: {
    xml_path: "/music/collection.xml",
    imported_at: "2026-09-03T10:00:00Z",
    xml_modified_at: "2026-09-03T09:00:00Z",
    xml_size_bytes: 2048,
    track_count: 40,
    playlist_count: 2,
    exists: true,
    changed: false,
  },
};

function factsWith(keys: number): LibraryQuickFacets {
  return {
    keys: Array.from({ length: keys }, (_unused, i) => ({ value: `${i + 1}A`, count: 4 })),
    no_key: 0,
    bpm: { min: 122, max: 128, missing: 0 },
    genres: [],
    genres_total: 0,
    genres_truncated: false,
    total: 36,
    total_seconds: 13920,
    duration_missing: 0,
  };
}

function header(facts: LibraryQuickFacets | null) {
  return render(
    <LibraryHeader
      summary={SUMMARY}
      scopeName="All tracks"
      scopeTrail={[]}
      facts={facts}
      fallbackCount={40}
      busy={null}
      busyLabel={null}
      onCheck={vi.fn()}
      onImport={vi.fn()}
      onExport={vi.fn()}
    />,
  );
}

describe("the key legend in the Library header", () => {
  it("explains the two marks when the view has a key", () => {
    header(factsWith(3));
    const legend = screen.getByTestId("library-key-legend");
    expect(legend).toHaveTextContent("checked on Beatport");
    expect(legend).toHaveTextContent("from your file");
    expect(legend.querySelector('.key-chip__mark--checked [data-icon="check"]')).not.toBeNull();
    expect(legend.querySelector(".key-chip__mark--file")).toHaveTextContent("?");
    // The sample chips are decoration: the words beside them carry it.
    for (const chip of legend.querySelectorAll(".key-chip")) {
      expect(chip.closest('[aria-hidden="true"]')).not.toBeNull();
    }
  });

  it("is not there when the view has no key, or before the facts arrive", () => {
    const { unmount } = header(factsWith(0));
    expect(screen.queryByTestId("library-key-legend")).toBeNull();
    unmount();
    header(null);
    expect(screen.queryByTestId("library-key-legend")).toBeNull();
  });
});
