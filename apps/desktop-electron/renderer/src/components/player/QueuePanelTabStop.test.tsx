/**
 * removing the selected queue row with Delete leaves `selectedId` naming a row
 * that no longer exists, so no row keeps tabIndex 0 and the list drops out of the Tab order.
 */
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { PlayerSnapshot, QueueItem, QueueWindow } from "../../api/cuepointBridge.types";
import { ToastProvider } from "../Toast";
import { QueuePanel } from "./QueuePanel";
import { resetPlayerStore } from "./playerStore";
import { EMPTY_AUDIO_STATE } from "./playerFormat";

function makeItem(index: number): QueueItem {
  return {
    id: `q${index}`,
    trackId: index,
    filePath: `/music/${index}.flac`,
    title: `Track ${index}`,
    artist: `Artist ${index}`,
    key: "8A",
    bpm: 128,
    durationSeconds: 300,
    status: index === 0 ? "playing" : "pending",
  };
}

function snapshot(length: number): PlayerSnapshot {
  return {
    status: { available: true, running: true, reconnecting: false, restartAttempts: 0 },
    playback: {
      filePath: "/music/0.flac",
      playing: true,
      paused: false,
      positionSeconds: 1,
      durationSeconds: 300,
      volume: 100,
      muted: false,
    },
    queue: {
      length,
      currentId: "q0",
      currentIndex: 0,
      currentItem: makeItem(0),
      shuffle: false,
      repeat: "off",
    },
    audio: EMPTY_AUDIO_STATE,
  };
}

let all: QueueItem[];
let push: ((state: PlayerSnapshot) => void) | null = null;

beforeEach(() => {
  resetPlayerStore();
  all = [0, 1, 2, 3].map(makeItem);
  window.cuepoint = {
    player: {
      getState: vi.fn().mockResolvedValue(snapshot(all.length)),
      subscribeState: vi.fn((onState: (state: PlayerSnapshot) => void) => {
        push = onState;
        onState(snapshot(all.length));
        return vi.fn();
      }),
      queueWindow: vi.fn(
        async (offset: number, limit: number): Promise<QueueWindow> => ({
          offset,
          total: all.length,
          items: all.slice(offset, offset + limit),
        }),
      ),
      removeFromQueue: vi.fn(async (id: string) => {
        all = all.filter((item) => item.id !== id);
      }),
      jumpTo: vi.fn().mockResolvedValue(undefined),
      moveInQueue: vi.fn().mockResolvedValue(undefined),
      addToQueue: vi.fn().mockResolvedValue(undefined),
      clearQueue: vi.fn().mockResolvedValue(undefined),
    },
  } as unknown as typeof window.cuepoint;
});

afterEach(() => {
  resetPlayerStore();
  delete (window as { cuepoint?: unknown }).cuepoint;
});

const rows = () => screen.queryAllByRole("option");

describe("queue Delete keeps a Tab stop", () => {
  it("some row is still tabbable after the selected row is deleted", async () => {
    render(
      <ToastProvider>
        <QueuePanel onClose={() => undefined} />
      </ToastProvider>,
    );
    await waitFor(() => expect(rows().length).toBe(4));
    fireEvent.click(rows()[2]!);
    expect(rows()[2]!.tabIndex).toBe(0);
    fireEvent.keyDown(rows()[2]!, { key: "Delete" });
    act(() => push?.(snapshot(3)));
    await waitFor(() => expect(rows().length).toBe(3));
    const tabbable = rows().filter((row) => row.tabIndex === 0);
    expect(tabbable.length).toBe(1);
  });
});
