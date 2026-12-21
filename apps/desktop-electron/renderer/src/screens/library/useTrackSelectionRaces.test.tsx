/**
 * R1, R2: a shift-range that crosses unloaded rows resolves its ids later.
 * If the user clicks another row, or the query changes, before the answer
 * arrives, the late ids must not be merged into the new selection.
 */
import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { LibraryTrackRow } from "../../api/cuepointBridge.types";
import { DEFAULT_LIBRARY_QUERY, type LibraryQuery } from "./libraryQuery";
import { useTrackSelection } from "./useTrackSelection";

function row(index: number): LibraryTrackRow {
  return { id: index + 1, title: `T${index + 1}` } as unknown as LibraryTrackRow;
}
const loaded = (index: number) => (index < 100 ? row(index) : undefined);

let release: (() => void) | null = null;

beforeEach(() => {
  release = null;
  const browseLibrary = vi.fn(
    (params: Record<string, unknown>) =>
      new Promise((resolve) => {
        const offset = (params.offset as number) ?? 0;
        const limit = (params.limit as number) ?? 100;
        const ids = Array.from({ length: limit }, (_, i) => offset + i + 1);
        release = () =>
          resolve({
            query: "",
            total: 50_000,
            limit,
            offset,
            tracks: [],
            library_empty: false,
            mode: "browse",
            track_ids: ids,
          });
      }),
  );
  (window as unknown as { cuepoint?: unknown }).cuepoint = { browseLibrary };
});

const plain = { shiftKey: false, ctrlKey: false, metaKey: false };
const shift = { shiftKey: true, ctrlKey: false, metaKey: false };

describe("late shift-range ids", () => {
  it("are not merged into a selection made by a later plain click", async () => {
    const { result } = renderHook(() =>
      useTrackSelection(DEFAULT_LIBRARY_QUERY, 50_000, loaded),
    );
    act(() => result.current.onRowClick(row(0), 0, plain));
    act(() => result.current.onRowClick(row(500), 500, shift));
    // Before the engine answers, the user plain-clicks one track.
    act(() => result.current.onRowClick(row(10), 10, plain));
    expect(result.current.count).toBe(1);
    await act(async () => {
      release?.();
      await Promise.resolve();
      await Promise.resolve();
    });
    // Only track 11 should be selected.
    expect(result.current.count).toBe(1);
  });

  it("are not merged into the selection after the query changed", async () => {
    let query: LibraryQuery = DEFAULT_LIBRARY_QUERY;
    const { result, rerender } = renderHook(() => useTrackSelection(query, 50_000, loaded));
    act(() => result.current.onRowClick(row(0), 0, plain));
    act(() => result.current.onRowClick(row(500), 500, shift));
    query = { ...DEFAULT_LIBRARY_QUERY, q: "techno" };
    rerender();
    expect(result.current.count).toBe(0);
    await act(async () => {
      release?.();
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(result.current.count).toBe(0);
  });
});

describe("shift range replaces the previous shift range", () => {
  it("shift-clicking a nearer row after an overshoot shrinks the selection", () => {
    const { result } = renderHook(() => useTrackSelection(DEFAULT_LIBRARY_QUERY, 50_000, loaded));
    act(() => result.current.onRowClick(row(10), 10, plain));
    act(() => result.current.onRowClick(row(20), 20, shift)); // overshoot: 10..20
    expect(result.current.count).toBe(11);
    act(() => result.current.onRowClick(row(15), 15, shift)); // meant 10..15
    // Every desktop file list (and Rekordbox) now has 10..15 = 6 tracks selected.
    expect(result.current.count).toBe(6);
  });
});
