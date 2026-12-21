/**
 * the open queue panel re-reads its rows only when `selectQueueRevision`
 * (length, currentId, shuffle, repeat) changes. When the track that fails is the one that ends
 * playback (the only track, or the last of a queue that all failed), main marks it failed but
 * keeps it current (playbackController advanceAfterFailure -> stop, queue.current unchanged), so
 * the revision does not move and the panel keeps drawing it as "playing" with no
 * "Could not play" line (BAR-9), while the bar above says it failed.
 */
import { act, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { PlayerSnapshot, QueueItem, QueueWindow } from "../../api/cuepointBridge.types";
import { ToastProvider } from "../Toast";
import { QueuePanel } from "./QueuePanel";
import { resetPlayerStore } from "./playerStore";
import { EMPTY_AUDIO_STATE } from "./playerFormat";

let item: QueueItem;
let push: ((state: PlayerSnapshot) => void) | null = null;

function snapshot(playing: boolean): PlayerSnapshot {
  return {
    status: { available: true, running: true, reconnecting: false, restartAttempts: 0 },
    playback: {
      filePath: playing ? item.filePath : null,
      playing,
      paused: false,
      positionSeconds: null,
      durationSeconds: null,
      volume: 100,
      muted: false,
    },
    queue: { length: 1, currentId: item.id, currentIndex: 0, currentItem: { ...item }, shuffle: false, repeat: "off" },
    audio: EMPTY_AUDIO_STATE,
  };
}

beforeEach(() => {
  resetPlayerStore();
  item = {
    id: "q1",
    trackId: 1,
    filePath: "/media/usb/a.flac",
    title: "Track A",
    artist: "Artist",
    key: "8A",
    bpm: 128,
    durationSeconds: 300,
    status: "playing",
  };
  window.cuepoint = {
    player: {
      getState: vi.fn().mockResolvedValue(snapshot(true)),
      subscribeState: vi.fn((onState: (state: PlayerSnapshot) => void) => {
        push = onState;
        onState(snapshot(true));
        return vi.fn();
      }),
      queueWindow: vi.fn(
        async (offset: number): Promise<QueueWindow> => ({ offset, total: 1, items: [{ ...item }] }),
      ),
      removeFromQueue: vi.fn(),
      jumpTo: vi.fn(),
      moveInQueue: vi.fn(),
      addToQueue: vi.fn(),
      clearQueue: vi.fn(),
    },
  } as unknown as typeof window.cuepoint;
});

afterEach(() => {
  resetPlayerStore();
  delete (window as { cuepoint?: unknown }).cuepoint;
});

describe("the queue panel when the only track fails", () => {
  it("shows the row as failed once main says so", async () => {
    render(
      <ToastProvider>
        <QueuePanel onClose={() => undefined} />
      </ToastProvider>,
    );
    await waitFor(() => expect(screen.getAllByRole("option")).toHaveLength(1));
    expect(screen.getByRole("option")).toHaveAttribute("data-status", "playing");

    // Main: end-file error -> markFailed(current) -> idle -> stop; current stays the same item.
    item = { ...item, status: "failed", failure: "the file is missing or could not be opened" };
    act(() => push?.(snapshot(false)));

    await waitFor(() => expect(screen.getByRole("option")).toHaveAttribute("data-status", "failed"), {
      timeout: 1000,
    });
  });
});
