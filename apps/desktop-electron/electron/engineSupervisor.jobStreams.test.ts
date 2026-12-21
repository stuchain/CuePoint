import { describe, expect, it } from "vitest";

import { EngineSupervisor } from "./engineSupervisor";

/**
 * M1: a job stream closed and opened again for the same job in quick
 * succession (a page that follows a job unmounting while another mounts) loses
 * track of the second stream. The first stream's `finally` runs after the abort
 * and deletes the map entry the second subscribe made, so the second
 * unsubscribe can no longer abort its SSE request.
 */

interface FakeStream {
  signal: AbortSignal;
  aborted: boolean;
}

function supervisorWithFakeStreams(): { sup: EngineSupervisor; streams: FakeStream[] } {
  const sup = new EngineSupervisor();
  const streams: FakeStream[] = [];
  const client = {
    streamJobEvents: (_jobId: string, signal: AbortSignal) =>
      new Promise<void>((_resolve, reject) => {
        const entry: FakeStream = { signal, aborted: false };
        streams.push(entry);
        // Like fetch: an abort rejects the request.
        signal.addEventListener("abort", () => {
          entry.aborted = true;
          reject(new Error("aborted"));
        });
      }),
  };
  (sup as unknown as { readyClient: () => Promise<unknown> }).readyClient = async () => client;
  return { sup, streams };
}

const sender = { isDestroyed: () => false, send: () => undefined } as never;

const flush = async (): Promise<void> => {
  for (let i = 0; i < 10; i += 1) await Promise.resolve();
  await new Promise((resolve) => setTimeout(resolve, 0));
};

describe("subscribeJobEvents: unsubscribe then subscribe again for the same job", () => {
  it("the second unsubscribe aborts the second stream", async () => {
    const { sup, streams } = supervisorWithFakeStreams();

    sup.subscribeJobEvents("job-1", 1, sender);
    await flush();
    expect(streams).toHaveLength(1);

    // Same commit: one follower leaves, another arrives.
    sup.unsubscribeJobEvents("job-1", 1);
    sup.subscribeJobEvents("job-1", 1, sender);
    await flush(); // the first stream's rejection and `finally` run now
    expect(streams).toHaveLength(2);
    expect(streams[0]!.aborted).toBe(true);

    // The last follower leaves: its stream must be closed.
    sup.unsubscribeJobEvents("job-1", 1);
    await flush();
    expect(streams[1]!.aborted).toBe(true);
  });
});

describe("subscribeJobEvents: the aborted stream's end reaches the new follower", () => {
  it("sends no engine:jobEventEnd for a stream the renderer itself closed", async () => {
    const { sup } = supervisorWithFakeStreams();
    const sent: Array<{ channel: string; payload: unknown }> = [];
    const recording = {
      isDestroyed: () => false,
      send: (channel: string, payload: unknown) => sent.push({ channel, payload }),
    } as never;

    sup.subscribeJobEvents("job-1", 1, recording);
    await flush();
    sup.unsubscribeJobEvents("job-1", 1);
    // The preload has already registered the new follower's end handler for "job-1".
    sup.subscribeJobEvents("job-1", 1, recording);
    await flush();

    // The preload's end handler matches on jobId only, so this frame removes the NEW
    // follower's listeners and its progress stops.
    expect(sent.filter((m) => m.channel === "engine:jobEventEnd")).toEqual([]);
  });
});
