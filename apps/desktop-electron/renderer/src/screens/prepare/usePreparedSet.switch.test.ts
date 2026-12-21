/**
 * Regression (F3): an edit's settle re-read of the Set the page has just left lands with a newer
 * ticket than the read of the Set it moved to, so the new Set's answer is dropped and the
 * page shows "Loading the Set" until something else reloads it.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, renderHook, waitFor } from "@testing-library/react";

import { usePreparedSet } from "./usePreparedSet";

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((r) => (resolve = r));
  return { promise, resolve };
}

const ok = <T,>(value: T) => ({ value, refusal: null });

afterEach(() => {
  delete (window as unknown as { cuepoint?: unknown }).cuepoint;
});

describe("usePreparedSet across a Set switch", () => {
  it("shows the new Set after an edit on the old one settles late", async () => {
    const move = deferred<{ value: unknown; refusal: null }>();
    const plan = vi.fn(async ({ set_id }: { set_id: number }) => ok({ id: set_id, name: `Set ${set_id}` }));
    const entries = vi.fn(async ({ set_id }: { set_id: number }) => ok({ set_id, entries: [] }));
    const analysis = vi.fn(async ({ set_id }: { set_id: number }) => ok({ set_id, counts: {} }));
    (window as unknown as { cuepoint: unknown }).cuepoint = {
      sets: { plan, entries, analysis, moveEntry: () => move.promise },
    };
    const onMessage = vi.fn();
    const onGone = vi.fn();
    const view = renderHook(({ setId }: { setId: number }) => usePreparedSet({ setId, onMessage, onGone }), {
      initialProps: { setId: 1 },
    });
    await waitFor(() => expect(view.result.current.set?.setId).toBe(1));

    // Alt+Down on Set 1: the move is in flight, and settles with a re-read of Set 1.
    const editOnOne = view.result.current.edit((sets: any) => sets.moveEntry({ entry_id: 5, position: 2 }), {
      settle: true,
    });
    // The person opens Set 2 meanwhile.
    view.rerender({ setId: 2 });
    await act(async () => {
      await Promise.resolve();
    });
    // Set 1's move answers; its settle read is made after Set 2's read was started.
    await act(async () => {
      move.resolve(ok({}));
      await editOnOne;
    });
    await act(async () => {
      await new Promise((r) => setTimeout(r, 20));
    });
    expect(view.result.current.loading).toBe(false);
    // Set 2 was read (plan asked for it), yet nothing is shown for it.
    expect(plan).toHaveBeenCalledWith({ set_id: 2 });
    expect(view.result.current.set?.setId).toBe(2);
  });
});
