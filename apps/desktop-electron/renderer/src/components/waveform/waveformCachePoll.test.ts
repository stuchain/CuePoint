/**
 * R3: the analysis poll has no in-flight guard. While the engine is slow to answer
 * `/waveforms/analysis` (busy decoding), every 2 s tick sends another request on top of the
 * ones still waiting, so they pile up without bound — the same class as the past
 * waveform-status polling overload.
 */
import { describe, expect, it, vi } from "vitest";

import type { WaveformAnswer, WaveformBatch, WaveformsQuery } from "../../api/cuepointBridge.types";
import { WaveformCache } from "./waveformCache";

const QUERY = { width: 120, marks: false };

describe("analysis poll", () => {
  it("does not send a new analysis read while the previous one is unanswered", async () => {
    const scheduled: (() => void)[] = [];
    const intervals = new Map<number, () => void>();
    let next = 1;
    const get = vi.fn(
      async (params: WaveformsQuery): Promise<WaveformAnswer<WaveformBatch>> => ({
        value: {
          width: params.width ?? null,
          paused: false,
          waveforms: params.track_ids.map((id) => ({
            track_id: id,
            state: "waiting",
            reason: null,
            duration_ms: null,
            loudness: null,
            data: null,
            marks: null,
          })),
          unknown: [],
        },
        refusal: null,
      }),
    );
    // The engine never answers the analysis read (it is busy).
    const analysis = vi.fn(() => new Promise<never>(() => undefined));
    const cache = new WaveformCache({
      bridge: () => ({ get, analysis }) as never,
      schedule: (run) => scheduled.push(run),
      setInterval: (run) => {
        const handle = next++;
        intervals.set(handle, run);
        return handle;
      },
      clearInterval: (handle) => intervals.delete(handle as number),
    });
    cache.show([1, 2, 3], QUERY);
    while (scheduled.length) scheduled.shift()!();
    await Promise.resolve();
    await Promise.resolve();
    expect(intervals.size).toBe(1);
    const tick = [...intervals.values()][0]!;
    // 30 seconds of a slow engine: 15 ticks.
    for (let i = 0; i < 15; i += 1) tick();
    expect(analysis.mock.calls.length).toBeLessThanOrEqual(1);
  });
});

describe("a read left over from before the poll stopped (R3)", () => {
  it("does not clear the mark of the newer read", async () => {
    const scheduled: (() => void)[] = [];
    const answers: (() => void)[] = [];
    const analysis = vi.fn(
      () => new Promise((resolve) => answers.push(() => resolve({ value: { analysed: 0, failed: 0 }, refusal: null }))),
    );
    const get = vi.fn(async (params: WaveformsQuery) => ({
      value: {
        width: params.width ?? null,
        paused: false,
        waveforms: params.track_ids.map((id) => ({
          track_id: id,
          state: "waiting",
          reason: null,
          duration_ms: null,
          loudness: null,
          data: null,
          marks: null,
        })),
        unknown: [],
      },
      refusal: null,
    }));
    const cache = new WaveformCache({
      bridge: () => ({ get, analysis }) as never,
      schedule: (run) => scheduled.push(run),
      setInterval: () => 1,
      clearInterval: () => undefined,
    });
    const release = cache.show([1], QUERY);
    while (scheduled.length) scheduled.shift()!();
    await new Promise((resolve) => setTimeout(resolve, 0));
    void cache.poll();
    // Nothing is shown any more, so following stops; then the track is shown again.
    release();
    cache.show([1], QUERY);
    void cache.poll();
    expect(analysis).toHaveBeenCalledTimes(2);
    answers[0]!();
    await new Promise((resolve) => setTimeout(resolve, 0));
    void cache.poll();
    expect(analysis).toHaveBeenCalledTimes(2);
  });
});
