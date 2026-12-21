/**
 * How much memory the app and the computer had, for a crash report (ELECTRON-8).
 *
 * A Windows tester's window ran out of memory four times in seven minutes on 1.0.5, and the
 * engine went silent in the same minute. The reports could not say whether the window grew or
 * the whole computer ran short, nor what the engine was doing. So a report of a window or a
 * helper process that died, and of an engine or player incident, carries a `memory` context:
 *
 * - the computer's total and free memory, read when the report is made;
 * - each Electron process kind's working set (main, the window, graphics, the rest), read then
 *   from `app.getAppMetrics()`;
 * - the engine's and the player's resident memory from the last look at the process table, with
 *   its age. Main looks every few minutes while reporting is on, and once more when the heartbeat
 *   gives up on the engine (before the kill, while the frozen engine still holds its memory);
 * - the job types the engine last listed as running or waiting, with that list's age.
 *
 * Only numbers and job type names: no paths, titles or anything else of the person's.
 */
import { footprint, type ProcessRow } from "./processMemory";

/** One entry of `app.getAppMetrics()`, as much as is read here (sizes in KB). */
export interface AppMetricLike {
  type: string;
  memory: { workingSetSize: number };
}

/** The engine's and the player's resident memory at one look. */
interface ChildLook {
  engineMb: number;
  playerMb: number | null;
  at: number;
}

interface JobsSeen {
  types: string[];
  at: number;
}

/** How often main looks at the process table while reporting is on. */
export const PROCESS_LOOK_EVERY_MS = 15 * 60_000;

/** The timed look is skipped while the window is hidden or minimised; a heartbeat miss looks regardless. */
export function timedLookWanted(window: { visible: boolean; minimized: boolean } | null): boolean {
  return window !== null && window.visible && !window.minimized;
}
/** The longest a look may take (PowerShell on a slow Windows PC takes a second or more). */
export const PROCESS_LOOK_TIMEOUT_MS = 15_000;

const ACTIVE_STATES = new Set(["running", "queued", "pending"]);

let lastLook: ChildLook | null = null;
let lastJobs: JobsSeen | null = null;

const mb = (kb: number): number => Math.round(kb / 1024);

/** Keep what a `GET /jobs` answer says is running or waiting: its job types, sorted, once each. */
export function noteJobs(answer: unknown, now: number = Date.now()): void {
  if (typeof answer !== "object" || answer === null) return;
  const jobs = (answer as { jobs?: unknown }).jobs;
  if (!Array.isArray(jobs)) return;
  const types = new Set<string>();
  for (const job of jobs) {
    if (typeof job !== "object" || job === null) continue;
    const { type, state } = job as { type?: unknown; state?: unknown };
    if (typeof type === "string" && typeof state === "string" && ACTIVE_STATES.has(state)) types.add(type);
  }
  lastJobs = { types: [...types].sort(), at: now };
}

/** Keep the engine's and the player's memory from a process table (main's descendants, by name). */
export function noteProcessTable(table: ProcessRow[], mainPid: number, now: number = Date.now()): void {
  const { engineMb, mpvMb } = footprint(table, mainPid, []);
  lastLook = { engineMb: Math.round(engineMb), playerMb: mpvMb === null ? null : Math.round(mpvMb), at: now };
}

/** What a report carries as its `memory` context. Sizes in MB, ages in seconds; null when not known. */
export function memoryPicture(
  metrics: readonly AppMetricLike[],
  system: { totalBytes: number; freeBytes: number },
  now: number = Date.now(),
): Record<string, number | string | null> {
  const byKind = { main: 0, window: 0, graphics: 0, other: 0 };
  for (const metric of metrics) {
    const kb = metric.memory?.workingSetSize ?? 0;
    if (metric.type === "Browser") byKind.main += kb;
    else if (metric.type === "Tab") byKind.window += kb;
    else if (metric.type === "GPU") byKind.graphics += kb;
    else byKind.other += kb;
  }
  const age = (at: number): number => Math.max(0, Math.round((now - at) / 1000));
  return {
    system_total_mb: Math.round(system.totalBytes / 1024 / 1024),
    system_free_mb: Math.round(system.freeBytes / 1024 / 1024),
    main_mb: mb(byKind.main),
    window_mb: mb(byKind.window),
    graphics_mb: mb(byKind.graphics),
    other_helpers_mb: mb(byKind.other),
    engine_mb: lastLook?.engineMb ?? null,
    player_mb: lastLook?.playerMb ?? null,
    processes_seen_s_ago: lastLook ? age(lastLook.at) : null,
    running_job_types: lastJobs ? lastJobs.types.join(",") || "none" : null,
    jobs_seen_s_ago: lastJobs ? age(lastJobs.at) : null,
  };
}

/** Forget what was seen; for tests. */
export function resetMemoryPicture(): void {
  lastLook = null;
  lastJobs = null;
}
