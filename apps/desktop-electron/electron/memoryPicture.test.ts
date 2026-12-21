import { afterEach, describe, expect, it } from "vitest";

import { PROCESS_LOOK_EVERY_MS, memoryPicture, noteJobs, noteProcessTable, resetMemoryPicture, timedLookWanted } from "./memoryPicture";

const GB = 1024 * 1024 * 1024;
const system = { totalBytes: 16 * GB, freeBytes: 5 * GB };

describe("the memory a crash report carries (ELECTRON-8)", () => {
  afterEach(() => resetMemoryPicture());

  it("adds up Electron's processes by kind, in MB, with the computer's memory", () => {
    const picture = memoryPicture(
      [
        { type: "Browser", memory: { workingSetSize: 300 * 1024 } },
        { type: "Tab", memory: { workingSetSize: 3900 * 1024 } },
        { type: "GPU", memory: { workingSetSize: 120 * 1024 } },
        { type: "Utility", memory: { workingSetSize: 30 * 1024 } },
        { type: "Utility", memory: { workingSetSize: 10 * 1024 } },
      ],
      system,
    );
    expect(picture).toMatchObject({
      system_total_mb: 16384,
      system_free_mb: 5120,
      main_mb: 300,
      window_mb: 3900,
      graphics_mb: 120,
      other_helpers_mb: 40,
    });
  });

  it("says the engine, the player and the jobs are not known before anything was seen", () => {
    expect(memoryPicture([], system)).toMatchObject({
      engine_mb: null,
      player_mb: null,
      processes_seen_s_ago: null,
      running_job_types: null,
      jobs_seen_s_ago: null,
    });
  });

  it("keeps the engine's and the player's memory from the last look, with its age", () => {
    noteProcessTable(
      [
        { pid: 10, ppid: 1, name: "CuePoint", rssKb: 300 * 1024 },
        { pid: 11, ppid: 10, name: "cuepoint-engine", rssKb: 2 * 1024 },
        { pid: 12, ppid: 11, name: "cuepoint-engine", rssKb: 2500 * 1024 },
        { pid: 13, ppid: 10, name: "mpv", rssKb: 90 * 1024 },
        { pid: 99, ppid: 1, name: "cuepoint-engine", rssKb: 9999 * 1024 },
      ],
      10,
      1_000,
    );
    expect(memoryPicture([], system, 61_000)).toMatchObject({
      engine_mb: 2502,
      player_mb: 90,
      processes_seen_s_ago: 60,
    });
  });

  it("keeps the job types that were running or waiting, once each, and says none when none were", () => {
    noteJobs(
      {
        jobs: [
          { type: "clean_match", state: "running" },
          { type: "file_check", state: "queued" },
          { type: "clean_match", state: "running" },
          { type: "library_import", state: "succeeded" },
          { type: 7, state: "running" },
        ],
        active_count: 3,
      },
      5_000,
    );
    expect(memoryPicture([], system, 7_000)).toMatchObject({
      running_job_types: "clean_match,file_check",
      jobs_seen_s_ago: 2,
    });

    noteJobs({ jobs: [], active_count: 0 }, 8_000);
    expect(memoryPicture([], system, 8_000).running_job_types).toBe("none");

    // An answer of another shape is ignored, and what was seen stays.
    noteJobs(null);
    noteJobs({ jobs: "x" });
    expect(memoryPicture([], system, 8_000).running_job_types).toBe("none");
  });
});

describe("the timed process look (H2)", () => {
  it("runs every 15 minutes, not every 3, and only while the window is shown", () => {
    expect(PROCESS_LOOK_EVERY_MS).toBe(15 * 60_000);
    expect(timedLookWanted({ visible: true, minimized: false })).toBe(true);
    expect(timedLookWanted({ visible: false, minimized: false })).toBe(false);
    expect(timedLookWanted({ visible: true, minimized: true })).toBe(false);
    expect(timedLookWanted(null)).toBe(false);
  });
});
