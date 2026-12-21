/**
 * Q5: a request started under the OLD question that fails after the question changed
 * writes its pages into the NEW question's `failedPages` (the ref was swapped for a new Set, and
 * `fail()` reads `failedPages.current` at call time, before its identity check). Those pages are
 * then never asked for under the new question: scrolling there shows placeholders for good, and
 * no error/Retry is shown because the status was never set. `useTrackWindow` (Library, Keys,
 * Clean tables) has the same shape in its `.catch` (useTrackWindow.ts ~324-333).
 */
import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { DiscoverAnswer } from "../../api/cuepointBridge.types";
import { PAGE_SIZE } from "../library/useTrackWindow";
import { useBeatportWindow } from "./useBeatportWindow";

interface Row {
  id: number;
}
interface Page {
  rows: Row[];
  total: number;
  window: { key: string };
}

describe("a stale failing request after the question changed", () => {
  it("does not stop the new question from loading the same pages", async () => {
    const total = PAGE_SIZE * 10;
    const all = Array.from({ length: total }, (_, i) => ({ id: i + 1 }));
    let key = "a";
    const rejects: Array<(e: Error) => void> = [];
    const fetch = vi.fn((offset: number, limit: number): Promise<DiscoverAnswer<Page>> => {
      // Deep pages asked under "a" hang, then fail (engine busy / restarting).
      if (key === "a" && offset >= PAGE_SIZE * 5) {
        return new Promise((_, reject) => rejects.push(reject));
      }
      return Promise.resolve({
        value: { rows: all.slice(offset, offset + limit), total, window: { key } },
        refusal: null,
      });
    });

    const hook = renderHook(
      ({ question }) =>
        useBeatportWindow<Row, Page>({ key: question, fetch, answers: (p) => p.window.key === question }),
      { initialProps: { question: "a" } },
    );
    await waitFor(() => expect(hook.result.current.status).toBe("ready"));

    // Scrolled deep under "a": that request is in flight.
    act(() => hook.result.current.source.requestWindow?.(PAGE_SIZE * 6, PAGE_SIZE * 6 + 20));
    expect(rejects.length).toBe(1);

    // New question (sort/filter changed).
    key = "b";
    hook.rerender({ question: "b" });
    await waitFor(() => expect(hook.result.current.page?.window.key).toBe("b"));

    // The old deep request now fails.
    await act(async () => {
      rejects[0]!(new Error("engine busy"));
      await Promise.resolve();
    });

    // Scroll to the same place under "b": it must be asked for.
    fetch.mockClear();
    act(() => hook.result.current.source.requestWindow?.(PAGE_SIZE * 6, PAGE_SIZE * 6 + 20));
    expect(fetch).toHaveBeenCalled();
    await waitFor(() => expect(hook.result.current.source.getRow(PAGE_SIZE * 6)).toEqual({ id: PAGE_SIZE * 6 + 1 }));
  });
});
