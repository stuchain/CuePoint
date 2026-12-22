import { spawn, type ChildProcess } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import net from "node:net";
import path from "node:path";
import { fileURLToPath } from "node:url";
import type { WebContents } from "electron";
import {
  EngineClient,
  type BackupEntry,
  type BackupList,
  type LibraryStatus,
  type ActivityFeed,
  type BeatportTokenStatusWire,
  type EngineJobList,
  type LibraryBrowseParams,
  type CompatibleKeys,
  type KeySource,
  type KeysPopulation,
  type LibraryFacet,
  type LibraryQuickFacets,
  type LibraryFilterVocabulary,
  type LibraryImportStarted,
  type LibraryPlaylistTree,
  type LibraryRefreshStarted,
  type LibrarySearchResponse,
  type LibrarySummary,
  type ArtworkSize,
  type LibraryTrackDetail,
  type FilterRuleSet,
  type BatchOperation,
  type BatchOutcome,
  type BatchSelection,
  type CollectionAdded,
  type CollectionEntry,
  type CollectionEntryPage,
  type CollectionNode,
  type CollectionSubtree,
  type CollectionTree,
  type FrozenCollection,
  type Tag,
  type TagVocabulary,
  type TrackHistory,
  type TrackMetadata,
  type ApplyOutcome,
  type ArtworkScanStarted,
  type AttemptCandidates,
  type BatchRevertOutcome,
  type DecisionOutcome,
  type DiscoverAnswer,
  type DiscoverJobStarted,
  type DiscoverOptions,
  type DiscoverRunDeleted,
  type DiscoverList,
  type DiscoverListDeleted,
  type DiscoverLists,
  type DiscoverRunHeader,
  type DiscoverRunList,
  type DiscoverRunTracksPage,
  type DiscoverRunGroups,
  type DiscoverGroupSummary,
  type BeatportPlaylists,
  type EntityBeatportHalf,
  type EntityPage,
  type SimilarTracks,
  type SetAcknowledged,
  type SetAnalysis,
  type SetAnswer,
  type SetChapterChanged,
  type SetChapterDeleted,
  type SetCreated,
  type SetCreatedFrom,
  type SetEntries,
  type SetEntryMoved,
  type SetEntryPlanChanged,
  type SetListSave,
  type SetListText,
  type SetNotesChanged,
  type SetPlan,
  type SetSuggestions,
  type SetUnacknowledged,
  type FollowChange,
  type FollowFeed,
  type FollowSeenChange,
  type FollowSuggestions,
  type FollowsList,
  type FollowSearch,
  type WantlistChange,
  type WantlistPage,
  type DuplicateGroup,
  type DuplicateGroupList,
  type DuplicateKept,
  type LibraryPending,
  type DuplicateScanStarted,
  type FieldRevert,
  type FileCheckStarted,
  type LibraryHealth,
  type StatisticsHealth,
  type StatisticsPlays,
  type StatisticsSpreads,
  type LibraryTrackRow,
  type MatchStarted,
  type ResumableMatches,
  type ReviewExportResult,
  type RekordboxExportHistory,
  type RekordboxExportPreviewAnswer,
  type RekordboxExportStartAnswer,
  type TagPreviewOutcome,
  type TagRestoreStarted,
  type TagWriteRecord,
  type TagWriteStarted,
  type TagCountOutcome,
  type CleanPlaylists,
  type TrackFolder,
  type TrackMatches,
  type WaveformAnalysisStatus,
  type WaveformAnswer,
  type WaveformBatch,
  type WaveformDataDeletion,
  type WaveformDetail,
  type WaveformDetailRequested,
  type WaveformsRequested,
} from "./engineClient";
import type { BuildInfo } from "./buildInfo";
import { getBundledEnginePath, shouldUseBundledEngine } from "./engineLaunch";
import { HEARTBEAT_TIMEOUT_MS, Heartbeat } from "./heartbeat";
import { withDecoderPath } from "./playerLaunch";
import { stopProcessTree } from "./processTree";
import {
  IncidentTracker,
  OUTPUT_TAIL_LINES,
  capLine,
  type OutputTail,
  type ProcessReporter,
  type StallEvidence,
} from "./processWatch";
import { clearStallDump, readStallDump } from "./stallDump";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
/** Repo root: works from source (`electron/`) and bundle (`electron-dist/`). */
const REPO_ROOT = path.resolve(__dirname, "../../..");

function resolveDevelopmentPython(): string {
  if (process.env.CUEPOINT_PYTHON) return process.env.CUEPOINT_PYTHON;

  const localPython =
    process.platform === "win32"
      ? path.join(REPO_ROOT, ".venv", "Scripts", "python.exe")
      : path.join(REPO_ROOT, ".venv", "bin", "python");
  if (fs.existsSync(localPython)) return localPython;

  return process.platform === "win32" ? "python" : "python3";
}

/**
 * Whether opening a window should start the engine. A running or starting engine is left
 * alone: starting kills the child first, and with it any job it is running (M7).
 */
export function engineNeedsStart(status: EngineStatus): boolean {
  return !status.connected && !status.starting && !status.reconnecting;
}

export interface EngineStatus {
  connected: boolean;
  version?: string;
  sessionId?: string;
  error?: string;
  /**
   * True while a bounded auto-restart is in progress (DEC-028), so the status
   * strip can say "reconnecting" rather than "offline" — they mean different
   * things to someone deciding whether to act.
   */
  reconnecting?: boolean;
  /** Restart attempts made since the engine last ran healthily. */
  restartAttempts?: number;
  /**
   * True while the engine has been spawned but has not yet answered `/health`.
   *
   * Its own state, because "not connected yet" and "not connected any more"
   * ask different things of the person reading the strip: the first is worth
   * waiting out, the second is worth acting on. A packaged macOS engine takes
   * about ten seconds to answer on a cold start (see `HEALTH_TIMEOUT_MS`), and
   * for all of it `getStatus()` used to report `connected: true` — every call
   * made in that window failed while the strip said the engine was there.
   */
  starting?: boolean;
}

/**
 * How long the engine gets to answer `/health` before it is called dead.
 *
 * This was 5 seconds (20 attempts, 250ms apart) and a packaged macOS engine
 * does not cold-start in five seconds. It is a PyInstaller one-file build: the
 * first run of a given build unpacks ~76MB into a temporary directory and
 * imports the whole engine before it can bind a socket, which measured **9.7s**
 * on an M5 Pro — so every engine call in the first ten seconds after launch
 * failed, on the run that matters most, the first one after installing.
 *
 * `scripts/build_engine_sidecar.py` learned this already and allows 90s, with
 * the same reasoning written next to it; the supervisor never did. The number
 * is deliberately generous and matches it: this bound exists to catch an engine
 * that never starts, not to police how long starting takes. The window does
 * not wait on it — `starting` tells the UI what is happening meanwhile — but
 * engine requests do (see `readyClient()`), so the first screen's data arrives
 * when the engine can give it rather than failing before it could.
 */
export const HEALTH_TIMEOUT_MS = 90_000;

/** How often `/health` is asked while waiting. */
export const HEALTH_POLL_MS = 250;

/**
 * How long a start that has used its `HEALTH_TIMEOUT_MS` and is still alive keeps being waited for,
 * in total from the spawn (ELECTRON-9). A slow Windows PC took longer than 90 s to bind its port;
 * giving up there left a live engine that was never marked healthy. After this the process tree is
 * killed and one more start is tried, with the same wait.
 */
export const SLOW_START_TOTAL_MS = 300_000;
/** How often `/health` is asked once the first budget is spent: the engine is slow, not to be nagged. */
export const SLOW_HEALTH_POLL_MS = 2_000;
/** A health wait found this far past its end (beyond one poll) lingers for news of a wake. */
export const LATE_POLL_MS = 5_000;
/** How long it lingers. */
export const WAKE_GRACE_MS = 1_000;
/** How long a request made while the engine starts waits for it before failing as "engine not running". */
export const READY_HOLD_MS = 120_000;

/** The line the engine prints at each startup phase (`engine/__main__.py`, `server.py`). */
const ENGINE_PHASE_PREFIX = "cuepoint-engine: phase ";

/** The startup phase named by one engine stdout line, or null when it is not a phase line (pure). */
export function enginePhaseOf(line: string): string | null {
  const text = line.trim();
  return text.startsWith(ENGINE_PHASE_PREFIX) ? text.slice(ENGINE_PHASE_PREFIX.length).trim() : null;
}

/** What the health asks of one launch found, for the warning about a slow start. */
interface HealthStats {
  attempts: number;
  /** The connection was refused or failed outright: nothing is listening yet. */
  refused: number;
  /** The connection was accepted and the ask outlasted its time: listening, but busy. */
  timedOut: number;
  /** Anything else: a non-OK status, a body that was not JSON, an unexpected error. */
  other: number;
}

/**
 * How hard CuePoint tries to bring a dead engine back (DEC-028).
 *
 * Bounded on purpose. Unlimited restarts would hide a crash-looping engine
 * behind a flickering status; three attempts recover the transient case and
 * then stop and say so, leaving the user a Restart engine control.
 */
const MAX_RESTART_ATTEMPTS = 3;
/** How long a killed engine gets to be seen exiting before it is treated as gone anyway. */
const HEARTBEAT_KILL_GRACE_MS = 5_000;
/** Heartbeat-triggered restarts allowed within the window; a stop beyond them is given up on. */
const HEARTBEAT_RESTARTS_BEFORE_GIVING_UP = 3;
const HEARTBEAT_GIVE_UP_WINDOW_MS = 10 * 60_000;
const RESTART_BACKOFF_MS = [1000, 2000, 4000];

interface EngineSupervisorOptions {
  /**
   * The mpv the engine analyses audio with, resolved at each launch, or null
   * when there is none (WAVE-01, DEC-123). Resolved per launch rather than
   * once, as the player resolves its own binary, so a fetch mid-session is
   * noticed at the next restart.
   */
  decoderPath?: () => string | null;
  /**
   * Whether the engine may send error reports, resolved at each launch like
   * `decoderPath` so a restart carries the current choice (REPORT-01, DEC-128).
   * Absent reads as off.
   */
  errorReporting?: () => boolean;
  /**
   * Which build this is (`buildInfo.ts`), told to the engine so its reports carry the release,
   * `dist` and environment main's do (REPORT-07, DEC-126). Absent, the engine is told none.
   */
  build?: BuildInfo;
  /**
   * Where the engine's incidents go (REPORT-05): an exit that was not asked for, each restart,
   * a give-up, a launch that failed. `main.ts` passes `processReporter`; the supervisor never
   * imports the Sentry SDK. Absent, nothing is reported.
   */
  reporter?: ProcessReporter;
  /**
   * Called after every successful health wait: the first start, the user's `restart()` and an
   * automatic restart alike. The engine keeps the Beatport session token only in memory, so main
   * uses this to push the stored one again. Never awaited; a throw is swallowed.
   */
  onStarted?: () => void;
  /**
   * Called whenever the status `getStatus()` reports may have changed: an exit nobody asked
   * for, entering or leaving a restart, healthy, giving up, and the person's restart starting
   * and ending. Main pushes it to the window, which re-reads at once instead of at its next
   * poll (a killed engine can be back before that). Never awaited; a throw is swallowed.
   */
  onStatusChanged?: () => void;
  /**
   * Whether the last session of the app ended uncleanly (`sessionLock.ts`), read at each launch.
   * The engine is told (`CUEPOINT_UNCLEAN_EXIT=1`) so its library check follows (HARDEN-03).
   */
  uncleanExit?: () => boolean;
  /**
   * Whether the engine is started with its test-only routes (`CUEPOINT_TEST_HOOKS=1`), read at each
   * launch. `main.ts` says yes only when its own `CUEPOINT_E2E` is set (HARDEN-05).
   */
  testHooks?: () => boolean;
  /**
   * The file the engine writes its stall dump to (`engine-stall.txt`, ELECTRON-3), told to it at
   * each launch as `CUEPOINT_STALL_FILE`. When the heartbeat kills the engine, or a start gives up,
   * its tail goes out with the incident. Absent: the engine uses its own logs folder and nothing
   * is read.
   */
  stallFile?: () => string | null;
  /**
   * The heartbeat's first unanswered probe of this engine: it may be freezing, and is still there
   * to be looked at (main reads its memory for the report a kill would make, ELECTRON-8).
   */
  onHeartbeatMissed?: () => void;
  /** Replaces the heartbeat's 15 s, 10 s and three misses; for tests. */
  heartbeat?: { intervalMs?: number; timeoutMs?: number; maxMisses?: number };
  /** Replaces `RESTART_BACKOFF_MS`; for tests. */
  restartBackoffMs?: readonly number[];
  /**
   * Replaces `HEALTH_TIMEOUT_MS`; for tests. On its own it is the whole wait (no extended wait, no
   * restart of a silent engine); set `slowStartTotalMs` as well to test those.
   */
  healthTimeoutMs?: number;
  /** Replaces `SLOW_START_TOTAL_MS` (from the spawn, so not less than `healthTimeoutMs`); for tests. */
  slowStartTotalMs?: number;
  /** Replaces the 120 s a request waits for a start in flight (`readyClient()`); for tests. */
  readyHoldMs?: number;
  /** Replaces `SLOW_HEALTH_POLL_MS`; for tests. */
  slowHealthPollMs?: number;
  /**
   * Replaces what is spawned, for tests with a stand-in engine. It is given nothing of the
   * environment: `engineEnvironment()` is still what the child runs with.
   */
  command?: () => { command: string; args: string[]; cwd?: string };
}

interface EngineEnvironmentInput {
  port: number;
  token: string;
  sessionId: string;
  parentPid: number;
  decoderPath: string | null;
  errorReporting: boolean;
  /** The last session ended uncleanly: told to the engine as `CUEPOINT_UNCLEAN_EXIT=1` (HARDEN-03). */
  uncleanExit?: boolean;
  /** The engine honours its test-only routes (`CUEPOINT_TEST_HOOKS=1`, HARDEN-05). */
  testHooks?: boolean;
  /** Where the engine writes its stall dump (`CUEPOINT_STALL_FILE`); null leaves it to the engine. */
  stallFile?: string | null;
  /** This launch's mark on the stall file's `armed` line (`CUEPOINT_STALL_TOKEN`). */
  stallToken?: string | null;
  build?: Pick<BuildInfo, "release" | "dist" | "environment">;
  env?: NodeJS.ProcessEnv;
}

/**
 * Everything the engine is spawned with in its environment.
 *
 * Pure, so what the engine is told can be checked without spawning it.
 */
export function engineEnvironment(input: EngineEnvironmentInput): NodeJS.ProcessEnv {
  const inherited = input.env ?? process.env;
  const dsn = (inherited.CUEPOINT_SENTRY_DSN ?? "").trim();
  const env: NodeJS.ProcessEnv = {
    ...inherited,
    CUEPOINT_HOST: "127.0.0.1",
    CUEPOINT_PORT: String(input.port),
    CUEPOINT_TOKEN: input.token,
    CUEPOINT_SESSION_ID: input.sessionId,
    // Always set, so an inherited value never decides it (REPORT-01, DEC-128).
    CUEPOINT_ERROR_REPORTING: input.errorReporting ? "1" : "0",
    // Always set, empty when unknown, so an inherited value never decides what build the engine
    // says it is (REPORT-07). The engine reads empty as "not given".
    CUEPOINT_RELEASE: input.build?.release ?? "",
    CUEPOINT_DIST: input.build?.dist ?? "",
    CUEPOINT_ENVIRONMENT: input.build?.environment ?? "",
    CUEPOINT_HEADLESS: "1",
    // This process, not the engine's parent: a packaged engine's parent is
    // its own bootloader. The engine ends itself when this process has gone,
    // however it went (EXPORT-07, `parent_watch.py`).
    CUEPOINT_PARENT_PID: String(input.parentPid),
    // Always UTF-8, never the user's Windows code page (HARDEN-06): a library path, a title or a
    // log line with a Greek or Japanese letter in it is read and written the same on every system.
    PYTHONUTF8: "1",
    PYTHONIOENCODING: "utf-8",
  };
  // Told off, the engine is told off, in the one spelling it reads (REPORT-08). Told nothing, it
  // resolves its own DSN (the sidecar's built-in one when packaged, DEC-148): main's DSN, the
  // Electron project's, is never made up for it. A DSN set by hand is passed on as it is.
  // Both only ever set by main, so an inherited value never decides them (HARDEN-03, HARDEN-05).
  if (input.uncleanExit) env.CUEPOINT_UNCLEAN_EXIT = "1";
  else delete env.CUEPOINT_UNCLEAN_EXIT;
  if (input.testHooks) env.CUEPOINT_TEST_HOOKS = "1";
  else delete env.CUEPOINT_TEST_HOOKS;
  if (input.stallFile) env.CUEPOINT_STALL_FILE = input.stallFile;
  else delete env.CUEPOINT_STALL_FILE;
  if (input.stallFile && input.stallToken) env.CUEPOINT_STALL_TOKEN = input.stallToken;
  else delete env.CUEPOINT_STALL_TOKEN;
  if (dsn.toLowerCase() === "off") env.CUEPOINT_SENTRY_DSN = "off";
  else if (dsn === "") delete env.CUEPOINT_SENTRY_DSN;
  return withDecoderPath(env, input.decoderPath);
}

/** How long a one-off run gets after its kill (or its exit) to settle. */
const RUN_KILL_GRACE_MS = 2000;

/** Proof that the caller is the one that stopped the engine for maintenance. */
export interface MaintenanceToken {
  readonly maintenance: true;
}

/** How a one-off run of the engine ended (`runOnce`). */
export interface EngineRunResult {
  /** The exit code; null when it did not exit by itself (timed out, or never spawned). */
  code: number | null;
  stdout: string;
  stderr: string;
  timedOut: boolean;
  /** Why it could not be spawned, when it could not. */
  spawnError?: string;
}

/** What a launch answers when `stop()` came before it could spawn. */
const SUPERSEDED: EngineStatus = { connected: false, error: "Engine start superseded" };
const STOPPED: EngineStatus = { connected: false, error: "Engine not running" };

/** The supervisor's view of the engine for a failed end-to-end call (no token, no secrets). */
export interface EngineDiagnostics {
  pid: number | null;
  port: number | null;
  healthy: boolean;
  status: EngineStatus;
  restartAttempts: number;
  reconnecting: boolean;
  spawned: number;
  exits: number;
  lastExit: { code: number | null; signal: string | null; uptimeMs: number } | null;
  heartbeatActive: boolean;
  heartbeatMisses: number;
  /** Milliseconds since the engine was spawned, since `/health` first answered it, and since the heartbeat was last answered (null when never). */
  sinceSpawnMs: number | null;
  sinceHealthyMs: number | null;
  sinceHeartbeatMs: number | null;
  stopRequested: boolean;
  maintenance: boolean;
  stdout: string[];
  stderr: string[];
}

export class EngineSupervisor {
  /** Wakes from sleep told by `watchPower`, and when the last one was (`performance.now`). */
  private wakes = 0;
  private wokeAt = -1;

  /**
   * A start the computer slept over waits its whole budget again on waking: on Windows the steady
   * clock may count through sleep (L3). `main.ts` passes `powerMonitor` once the app is ready.
   */
  watchPower(monitor: { on(event: "resume", listener: () => void): unknown }): void {
    monitor.on("resume", () => {
      this.wakes += 1;
      this.wokeAt = performance.now();
    });
  }

  constructor(private readonly options: EngineSupervisorOptions = {}) {
    this.incidents = new IncidentTracker("engine", options.reporter);
  }

  /** Tells `onStatusChanged` the status may have changed. Never throws. */
  private changed(): void {
    try {
      this.options.onStatusChanged?.();
    } catch {
      /* what main does with a status change must not break the supervisor */
    }
  }

  /** What the engine's exits and restarts add up to (`processWatch.ts`). */
  private readonly incidents: IncidentTracker;
  /**
   * The last lines the engine wrote, by stream (REPORT-05, fact 4).
   *
   * The pipes are read, not just kept: a pipe nobody reads fills (about 64 KB) and the engine's
   * next write blocks, in the middle of whatever request it was serving.
   */
  private stdoutTail: string[] = [];
  private stderrTail: string[] = [];
  /** When the current child was spawned, for the uptime an incident reports. */
  /** A clock that does not jump over sleep or a clock change (performance.now); -1 before the first spawn. */
  private spawnedAt = -1;
  /** When `/health` first answered the engine now running; for `diagnosticsForTest`. */
  private healthyAt = -1;
  /** What the health asks of the launch in flight found; reset at each spawn. */
  private healthStats: HealthStats = { attempts: 0, refused: 0, timedOut: 0, other: 0 };
  /**
   * A slow start is being killed and tried once more: the person still sees "Starting" across the
   * gap in which there is no child, not "Engine not running".
   */
  private retryingStart = false;
  /** Counts launches; a launch that finds it changed has been superseded and must do nothing more. */
  private launchSeq = 0;
  /** The latest startup phase the current child printed; per child, reset at each spawn. */
  private lastPhase: string | null = null;

  private child: ChildProcess | null = null;
  private port: number | null = null;
  private token: string | null = null;
  private sessionId: string = crypto.randomUUID();
  private version: string | undefined;
  /**
   * One SSE stream per renderer per job, shared by everyone watching it.
   *
   * Refcounted, and that is the whole point. Before LIBRARY-11 each subscribe
   * cancelled any earlier one for the same job, because there was only ever one
   * watcher. Now the status strip follows whatever job is running *and* the
   * Library page follows the job it started — the same job, from the same
   * renderer — and the second subscriber was silently killing the first. The
   * symptom was a page waiting forever for a job the engine had already
   * finished.
   */
  private jobStreams = new Map<string, { abort: AbortController; refs: number }>();
  private restartAttempts = 0;
  private reconnecting = false;
  /** Asks `/health` while the engine is up and calls it dead after three misses (HARDEN-05). */
  private heartbeat: Heartbeat | null = null;
  /** The child the heartbeat gave up on, so its exit is told as a stopped process, not a signal. */
  private stalledChild: ChildProcess | null = null;
  /** Whether a stopped (not exited) engine has been reported this session: once. */
  private stallReported = false;
  /** The stall now being handled is not the session's first, so it is a breadcrumb only. */
  private stallRepeat = false;
  /** When the heartbeat last killed the engine, within the give-up window. */
  private heartbeatKills: number[] = [];
  /** What the engine's stall file held when the heartbeat killed it (ELECTRON-3), for the incident. */
  private stallEvidence: StallEvidence | undefined;
  private stallToken: string | null = null;
  /** The stall now being handled is one too many: no restart follows it. */
  private stallGiveUp = false;
  /**
   * Whether `/health` has answered for the child now running.
   *
   * A spawned child is not a reachable engine, and `getStatus()` used to treat
   * the two as one. Set only by a successful health poll, and cleared whenever
   * a child is started or lost.
   */
  private healthy = false;
  /**
   * The start in flight, if any; requests made meanwhile wait for it.
   *
   * The window no longer waits for the engine, so the first screen asks for
   * its data while the engine is still starting. Refused then, the Library
   * read its summary as absent and said "No collection imported yet" to a
   * library that was there — and, having asked once, never asked again.
   */
  private startup: Promise<EngineStatus> | null = null;
  /** Set while `stop()` is deliberate, so quitting is not treated as a crash. */
  private stopping = false;
  private restartTimer: NodeJS.Timeout | null = null;
  /** Wakes the automatic restart that is waiting out its backoff, so `stop()` or a Restart can end it. */
  private wakeRestart: (() => void) | null = null;
  /**
   * Set by `stop()`, cleared by the next `start()`/`restart()`: the app (or a test) has asked for
   * no engine, so nothing may spawn one, whatever was in flight when it asked.
   */
  private stopRequested = false;
  /** Set by `stopForMaintenance()`, cleared by the next `start()`: the strip says why it is stopped. */
  private maintenance = false;
  /** Who may end the maintenance: the token `stopForMaintenance()` handed out. */
  private maintenanceToken: MaintenanceToken | null = null;
  /**
   * Counts the times someone other than an automatic restart took over (`stop()`, `restart()`). An
   * automatic restart remembers the count it began under and does nothing once it has changed, so a
   * stale one cannot bounce an engine that a Restart has just brought up, and a Restart is not
   * undone by the loop it replaced.
   */
  private generation = 0;

  /** How many engines this supervisor has spawned and how the last one ended; for `diagnosticsForTest`. */
  private spawnCount = 0;
  private exitCount = 0;
  private lastExit: { code: number | null; signal: string | null; uptimeMs: number } | null = null;

  /**
   * What an end-to-end spec prints when an engine call fails (`__cuepointTest.engineDiagnostics`):
   * the supervisor's view, with no token. Test hooks only, like `stallForTest`.
   */
  diagnosticsForTest(): EngineDiagnostics {
    if (!(this.options.testHooks?.() ?? false)) throw new Error("test hooks are not enabled");
    return {
      pid: this.child?.pid ?? null,
      port: this.port,
      healthy: this.healthy,
      status: this.getStatus(),
      restartAttempts: this.restartAttempts,
      reconnecting: this.reconnecting,
      spawned: this.spawnCount,
      exits: this.exitCount,
      lastExit: this.lastExit,
      heartbeatActive: this.heartbeat?.active ?? false,
      heartbeatMisses: this.heartbeat?.missed ?? 0,
      sinceSpawnMs: this.spawnedAt >= 0 ? performance.now() - this.spawnedAt : null,
      sinceHealthyMs: this.healthyAt >= 0 ? performance.now() - this.healthyAt : null,
      sinceHeartbeatMs: this.heartbeat?.lastAnsweredAt ? Date.now() - this.heartbeat.lastAnsweredAt : null,
      stopRequested: this.stopRequested,
      maintenance: this.maintenance,
      stdout: [...this.stdoutTail],
      stderr: [...this.stderrTail],
    };
  }

  /** The last lines of the engine's stdout and stderr, oldest first. Survives restarts. */
  recentOutput(): { stdout: readonly string[]; stderr: readonly string[] } {
    return { stdout: [...this.stdoutTail], stderr: [...this.stderrTail] };
  }

  /** One line into a bounded tail: capped in length, and the oldest dropped past `OUTPUT_TAIL_LINES`. */
  private noteLine(which: "stdout" | "stderr", line: string): void {
    if (line.trim() === "") return;
    const tail = which === "stdout" ? this.stdoutTail : this.stderrTail;
    tail.push(capLine(line));
    if (tail.length > OUTPUT_TAIL_LINES) tail.splice(0, tail.length - OUTPUT_TAIL_LINES);
  }

  /**
   * Read one of the child's pipes line by line, keeping a bounded tail, never blocking it.
   * The same shape as `PlayerSupervisor.drainOutput`; a chunk can end mid-line, so the
   * remainder waits for the next one.
   */
  private drain(child: ChildProcess, which: "stdout" | "stderr"): void {
    const stream = child[which];
    if (!stream) return;
    let partial = "";
    const keep = (line: string): void => {
      this.noteLine(which, line);
      // Per child: a line from one that has been replaced says nothing about the engine now running.
      if (which === "stdout" && this.child === child) {
        const phase = enginePhaseOf(line);
        if (phase !== null) this.lastPhase = phase;
      }
    };
    stream.setEncoding("utf-8");
    stream.on("data", (chunk: string) => {
      const lines = (partial + chunk).split(/\r?\n/);
      partial = lines.pop() ?? "";
      // A line with no end is as long as a runaway write; cap what is held for it.
      if (partial.length > 8192) {
        keep(partial);
        partial = "";
      }
      for (const line of lines) keep(line);
    });
    // The rest of a line the engine died in the middle of is the interesting one.
    stream.on("end", () => keep(partial));
    // A broken pipe at shutdown is not worth surfacing, and an unhandled one would take main down.
    stream.on("error", () => undefined);
  }

  /**
   * What to spawn for the engine: a stand-in (tests), the bundled sidecar, or development Python.
   * `extraArgs` follow the engine's own arguments. `launch()` and `runOnce()` both use it, so a
   * one-off run (the restore) resolves and is configured exactly as the engine is.
   */
  private spawnSpec(
    env: NodeJS.ProcessEnv,
    extraArgs: readonly string[],
  ): { command: string; args: string[]; cwd: string; env: NodeJS.ProcessEnv } | { error: string } {
    const standIn = this.options.command?.();
    if (standIn) {
      return {
        command: standIn.command,
        args: [...standIn.args, ...extraArgs],
        cwd: standIn.cwd ?? REPO_ROOT,
        env,
      };
    }
    if (shouldUseBundledEngine()) {
      const enginePath = getBundledEnginePath();
      if (!fs.existsSync(enginePath)) return { error: `Bundled engine not found: ${enginePath}` };
      return { command: enginePath, args: [...extraArgs], cwd: path.dirname(enginePath), env };
    }
    return {
      command: resolveDevelopmentPython(),
      args: ["-m", "cuepoint.engine", ...extraArgs],
      cwd: REPO_ROOT,
      env: { ...env, PYTHONPATH: path.join(REPO_ROOT, "src") },
    };
  }

  /**
   * Run the engine once with `extraArgs` and wait for it to exit (the restore, HARDEN-01). Only
   * ever called with the engine stopped. Never rejects: a spawn that fails or a run that outlasts
   * `timeoutMs` (the tree is then stopped) is in the answer.
   */
  runOnce(extraArgs: readonly string[], timeoutMs: number): Promise<EngineRunResult> {
    const env = engineEnvironment({
      port: 0,
      token: crypto.randomBytes(24).toString("hex"),
      sessionId: this.sessionId,
      parentPid: process.pid,
      decoderPath: this.options.decoderPath?.() ?? null,
      errorReporting: this.options.errorReporting?.() ?? false,
      uncleanExit: this.options.uncleanExit?.() ?? false,
      testHooks: this.options.testHooks?.() ?? false,
      build: this.options.build,
    });
    const spec = this.spawnSpec(env, extraArgs);
    if ("error" in spec) {
      return Promise.resolve({ code: null, stdout: "", stderr: "", timedOut: false, spawnError: spec.error });
    }
    return new Promise<EngineRunResult>((resolve) => {
      let stdout = "";
      let stderr = "";
      let timedOut = false;
      let done = false;
      let child: ChildProcess | null = null;
      const finish = (result: EngineRunResult): void => {
        if (done) return;
        done = true;
        clearTimeout(timer);
        resolve(result);
      };
      const timer = setTimeout(() => {
        timedOut = true;
        if (child) stopProcessTree(child, { force: true });
        // `close` may never come (a grandchild holding the pipes): settle anyway after a grace.
        const grace = setTimeout(
          () => finish({ code: null, stdout, stderr, timedOut: true }),
          RUN_KILL_GRACE_MS,
        );
        grace.unref?.();
      }, timeoutMs);
      timer.unref?.();
      try {
        child = spawn(spec.command, spec.args, {
          cwd: spec.cwd,
          env: spec.env,
          stdio: ["ignore", "pipe", "pipe"],
        });
      } catch (error) {
        finish({ code: null, stdout, stderr, timedOut: false, spawnError: (error as Error).message });
        return;
      }
      child.stdout?.on("data", (chunk: Buffer) => {
        stdout = (stdout + chunk.toString("utf8")).slice(-16_384);
      });
      child.stderr?.on("data", (chunk: Buffer) => {
        stderr = (stderr + chunk.toString("utf8")).slice(-16_384);
      });
      child.on("error", (error: Error) =>
        finish({ code: null, stdout, stderr, timedOut, spawnError: error.message }),
      );
      // `close` has everything the child wrote; `exit` is the fallback if the pipes never close.
      child.on("close", (code: number | null) => finish({ code, stdout, stderr, timedOut }));
      child.on("exit", (code: number | null) => {
        const late = setTimeout(() => finish({ code, stdout, stderr, timedOut }), RUN_KILL_GRACE_MS);
        late.unref?.();
      });
    });
  }

  /**
   * Stop the engine so something else may hold the library (a restore). Stops it as `stop()` does,
   * so nothing is counted as a crash or a restart, and the status says "Restoring" rather than
   * "not running" until the next `start()`. Until then `start()` and `restart()` refuse unless
   * given the token returned here, so a Restart pressed meanwhile cannot bring the engine up
   * beside a restore.
   */
  async stopForMaintenance(): Promise<MaintenanceToken> {
    const token: MaintenanceToken = { maintenance: true };
    this.maintenance = true;
    this.maintenanceToken = token;
    try {
      await this.stop();
    } catch {
      /* the token is still the caller's: it must be able to start the engine again */
    }
    return token;
  }

  getRepoRoot(): string {
    return REPO_ROOT;
  }

  /**
   * Make the running engine stop answering (the test-only stall route, HARDEN-05), for the crash
   * specs on every platform: the engine's port and token are this process's alone. Refused unless
   * this run has its test hooks on, as the engine would refuse it anyway.
   */
  async stallForTest(): Promise<number> {
    if (!(this.options.testHooks?.() ?? false)) throw new Error("test hooks are not enabled");
    if (this.port === null || this.token === null) throw new Error("the engine is not running");
    const res = await fetch(`http://127.0.0.1:${this.port}/api/v1/test/stall`, {
      method: "POST",
      headers: { Authorization: `Bearer ${this.token}`, "Content-Type": "application/json" },
      body: "{}",
    });
    return res.status;
  }

  /**
   * Start the engine, and hold every request made until it has answered.
   *
   * Deliberately not `async`: the start is recorded before this returns, so
   * a window created straight after it cannot ask for anything in between.
   */
  start(token?: MaintenanceToken, singleWait = false): Promise<EngineStatus> {
    // While stopped for maintenance (a restore holds the library), only the holder may start it.
    if (this.maintenance && (!token || token !== this.maintenanceToken)) {
      return Promise.resolve(this.getStatus());
    }
    this.stopRequested = false;
    this.maintenance = false;
    this.maintenanceToken = null;
    // `singleWait`: an automatic restart already retries by itself (`scheduleRestart`), so its
    // launch waits once and does not kill and retry inside.
    const run = this.launch(!singleWait);
    this.startup = run;
    void run
      .catch(() => undefined)
      .finally(() => {
        // A restart may have replaced it meanwhile; that one is still running.
        if (this.startup === run) this.startup = null;
      });
    return run;
  }

  private async launch(retryAllowed = true): Promise<EngineStatus> {
    const seq = ++this.launchSeq;
    // Superseded by a newer launch (a Restart, or stop() then start()) or stopped: do nothing more.
    const superseded = (): EngineStatus | null =>
      this.stopRequested ? STOPPED : seq !== this.launchSeq ? SUPERSEDED : null;
    // `stop()` kills the current child; that exit is ours, not a crash.
    this.stopping = true;
    this.healthy = false;
    this.changed();
    await this.killChild();
    this.stopping = false;
    let stale = superseded();
    if (stale) return stale;
    this.healthy = false;
    const port = await this.pickPort();
    // `stop()` may have come while the port was being found; spawning now would leave an engine
    // behind a quit that has already happened.
    stale = superseded();
    if (stale) return stale;
    this.port = port;
    this.token = crypto.randomBytes(24).toString("hex");
    // The scrubber removes it from anything reported (REPORT-04 left this unwired).
    this.options.reporter?.addToken?.(this.token);

    const baseEnv = engineEnvironment({
      port: this.port,
      token: this.token,
      sessionId: this.sessionId,
      parentPid: process.pid,
      decoderPath: this.options.decoderPath?.() ?? null,
      errorReporting: this.options.errorReporting?.() ?? false,
      // The same two a restore's one-off run is given. In effect only the test hooks were missing:
      // the engine only echoes the unclean-exit flag in its library state (the app's own check
      // follows the session marker), but it never served its test-only routes.
      uncleanExit: this.options.uncleanExit?.() ?? false,
      testHooks: this.options.testHooks?.() ?? false,
      stallFile: this.stallFilePath(),
      stallToken: this.newStallToken(),
      build: this.options.build,
    });
    // What an earlier engine left is not this one's (the engine truncates it at its own start too).
    clearStallDump(this.stallFilePath());

    const spec = this.spawnSpec(baseEnv, []);
    if ("error" in spec) {
      this.retryingStart = false;
      // Reported here and not by `main.ts`: this start resolves, it does not reject.
      this.incidents.startFailed(
        "missing",
        "bundled engine not found",
        "the bundled engine is missing from the install",
        this.outputTail(),
      );
      return { connected: false, error: spec.error };
    }
    this.child = spawn(spec.command, spec.args, {
      cwd: spec.cwd,
      env: spec.env,
      stdio: ["ignore", "pipe", "pipe"],
    });

    this.spawnedAt = performance.now();
    this.healthStats = { attempts: 0, refused: 0, timedOut: 0, other: 0 };
    this.lastPhase = null;
    this.retryingStart = false;
    this.healthyAt = -1;
    this.spawnCount += 1;
    this.drain(this.child, "stdout");
    this.drain(this.child, "stderr");

    const child = this.child;
    let exited = false;
    // Resolves when everything the child wrote has been read (its `close`).
    const closed = new Promise<void>((resolve) => child.once("close", () => resolve()));
    child.on("exit", (code: number | null, signal: NodeJS.Signals | null) => {
      exited = true;
      this.childGone(child, code, signal);
    });

    // A spawn that fails (no such binary) is an `error` event and no `exit`; unhandled, it would
    // be an uncaught exception in main. Its words go to the tail, where the scrubber reads them.
    child.on("error", (error: Error) => {
      this.noteLine("stderr", `[spawn] ${error.message}`);
      if (this.child !== child) return;
      this.child = null;
      this.healthy = false;
      this.changed();
      this.incidents.startFailed(
        "spawn",
        "engine could not be started",
        "the engine process could not be spawned",
        this.outputTail(),
      );
    });

    const budgetMs = this.options.healthTimeoutMs ?? HEALTH_TIMEOUT_MS;
    // A test that replaces the budget gets exactly that budget, unless it also sets the total.
    const extendedWait = this.options.healthTimeoutMs === undefined || this.options.slowStartTotalMs !== undefined;
    let ok = await this.pollHealth(budgetMs, HEALTH_POLL_MS, child, seq);
    stale = superseded();
    if (stale) return stale;
    // The first budget is spent and the child is alive: slow, not dead (ELECTRON-9). Say so once,
    // and keep waiting at a slower pace; the status stays "Starting" meanwhile.
    if (!ok && !exited && this.child === child && extendedWait) {
      this.incidents.slowStart(
        "health",
        {
          exit_code: null,
          signal: null,
          restarts: this.restartAttempts,
          uptime_ms: performance.now() - this.spawnedAt,
          exits: 0,
          reason: "the engine has not answered /health within its first budget; still waiting",
          elapsed_ms: performance.now() - this.spawnedAt,
          health_attempts: this.healthStats.attempts,
          health_refused: this.healthStats.refused,
          health_timed_out: this.healthStats.timedOut,
          health_other: this.healthStats.other,
          child_alive: true,
          last_phase: this.lastPhase,
        },
        this.outputTail(),
      );
      const totalMs = Math.max(budgetMs, this.options.slowStartTotalMs ?? SLOW_START_TOTAL_MS);
      ok = await this.pollHealth(
        Math.max(0, totalMs - (performance.now() - Math.max(this.spawnedAt, this.wokeAt))),
        this.options.slowHealthPollMs ?? SLOW_HEALTH_POLL_MS,
        child,
        seq,
      );
      stale = superseded();
      if (stale) return stale;
      if (ok) {
        this.options.reporter?.breadcrumb("process", `engine slow start ${Math.round((performance.now() - this.spawnedAt) / 1000)} s`, {
          elapsed_ms: performance.now() - this.spawnedAt,
          health_attempts: this.healthStats.attempts,
        });
      } else if (!exited && this.child === child) {
        // Still silent after the whole wait: the tree is killed (a hung engine and its bootloader
        // would otherwise hold the port and the database), and one more start is tried.
        this.retryingStart = true;
        this.changed();
        this.options.reporter?.breadcrumb("process", "engine silent after the extended wait; killing it", {
          elapsed_ms: performance.now() - this.spawnedAt,
          retry: retryAllowed,
        });
        // Read before the kill: a hung engine's watchdog has dumped its stacks by now (ELECTRON-3).
        const stall = this.readStall();
        await this.killChild();
        stale = superseded();
        if (stale) {
          // Whoever replaced this launch owns the status now; only a stop leaves it to us.
          if (this.stopRequested) this.retryingStart = false;
          return stale;
        }
        if (retryAllowed) {
          try {
            return await this.launch(false);
          } finally {
            this.retryingStart = false;
          }
        }
        // The second try failed as well: the existing start-failed report, with nothing left
        // running, so the status is "not running" and not "Starting" for good.
        this.retryingStart = false;
        this.incidents.startFailed(
          "health",
          "engine did not answer its health check",
          "the engine started but did not answer /health in time",
          this.outputTail(),
          stall,
        );
        this.changed();
        return { connected: false, error: "Engine health check failed or timed out" };
      }
    }
    if (!ok) {
      // An engine that died: let its last words arrive before they are read into a report.
      if (exited) await Promise.race([closed, new Promise<void>((resolve) => setTimeout(resolve, 1000).unref?.())]);
      // A child that is still there did not answer in time. One that exited is already the
      // incident's story (its exit was recorded above), and `startFailed` leaves it be.
      if (!exited && this.child === child) {
        this.incidents.startFailed(
          "health",
          "engine did not answer its health check",
          "the engine started but did not answer /health in time",
          this.outputTail(),
        );
      }
      return {
        connected: false,
        error: "Engine health check failed or timed out",
      };
    }
    stale = superseded();
    if (stale) return stale;
    // It answers: if it came back from an exit, that is the incident's one event.
    this.incidents.recovered(this.outputTail());
    this.startHeartbeat(child);
    try {
      this.options.onStarted?.();
    } catch {
      /* what main does with a started engine must not fail the start */
    }
    this.changed();
    return this.getStatus();
  }

  /**
   * A child is gone: it exited, or the heartbeat gave up waiting for it to. Runs once for a
   * child (the second call finds it already let go of).
   */
  private childGone(child: ChildProcess, code: number | null, signal: NodeJS.Signals | null): void {
    if (this.child === child) {
      this.exitCount += 1;
      this.lastExit = { code, signal, uptimeMs: performance.now() - this.spawnedAt };
    }
    if (this.child === child) this.stopHeartbeat();
    // `stop()` and a newer launch let go of a child before it exits: that exit is ours, not a
    // crash, and not an incident (REPORT-05). It must not touch the state of the child that
    // replaced it, nor start a restart.
    if (this.child !== child) return;
    this.child = null;
    this.healthy = false;
    if (this.stopping) return;
    this.changed();
    // An exit during a restart is still one that was not asked for: it is one more exit in
    // the open incident, though the restart already running will do the restarting.
    const stalled = this.stalledChild === child;
    if (stalled) this.stalledChild = null;
    // Read again once it is gone: the dump can land just after the heartbeat's read before the kill.
    const stallEvidence =
      stalled && this.stallEvidence !== undefined && this.stallEvidence.dump === null
        ? this.readStall()
        : stalled
          ? this.stallEvidence
          : undefined;
    const uptimeMs = performance.now() - this.spawnedAt;
    if (stalled && this.stallRepeat) {
      // Already reported this session: a step on the trail, not another event.
      try {
        this.options.reporter?.breadcrumb("process", "engine stopped answering", { uptime_ms: uptimeMs });
      } catch {
        /* reporting must never stop a supervisor */
      }
    } else {
      // What it was: a process that stopped answering, killed by us, not one that crashed.
      this.incidents.exited({ code, signal: stalled ? "heartbeat" : signal, uptimeMs }, stallEvidence);
    }
    if (stalled && this.stallGiveUp) {
      // Wedged again and again: stop restarting. The strip says so and offers Restart engine
      // (DEC-028's manual restart), which resets this.
      this.stallGiveUp = false;
      this.restartAttempts = MAX_RESTART_ATTEMPTS;
    }
    if (this.reconnecting) return;
    void this.scheduleRestart();
  }

  private stopHeartbeat(): void {
    this.heartbeat?.stop();
    this.heartbeat = null;
  }

  /**
   * While `child` is up, ask `/health` every 15 s (10 s to answer); three misses in a row call it
   * stopped (HARDEN-05). This finds a suspended, starved or wholly wedged process. A deadlock inside
   * one worker it cannot see: `/health` is answered on the server's own thread and reads no data.
   */
  private startHeartbeat(child: ChildProcess): void {
    this.stopHeartbeat();
    if (this.child !== child) return;
    const port = this.port;
    if (!port) return;
    const timeoutMs = this.options.heartbeat?.timeoutMs ?? HEARTBEAT_TIMEOUT_MS;
    const beat = new Heartbeat({
      ...this.options.heartbeat,
      probe: async () => {
        const abort = new AbortController();
        const timer = setTimeout(() => abort.abort(), timeoutMs);
        timer.unref?.();
        try {
          const res = await fetch(`http://127.0.0.1:${port}/health`, { signal: abort.signal });
          // Not read: only that it answered. The body is let go so nothing is held open.
          await res.body?.cancel().catch(() => undefined);
          return res.ok;
        } finally {
          clearTimeout(timer);
        }
      },
      onDead: () => this.heartbeatLost(child),
      onMiss: (misses) => {
        if (misses === 1 && this.child === child) this.options.onHeartbeatMissed?.();
      },
    });
    this.heartbeat = beat;
    beat.start();
  }

  /**
   * The engine has not answered for three beats: treat it as an exit. The tree is killed, which
   * is an exit the child handler sees, so the bounded restart (and its count toward DEC-028's
   * three) is the one a crash gets. Not during maintenance (a restore), and not when it is
   * stopping on purpose.
   */
  private heartbeatLost(child: ChildProcess): void {
    if (this.child !== child || this.stopping || this.stopRequested || this.maintenance) return;
    this.heartbeat = null;
    this.healthy = false;
    this.stalledChild = child;
    // Before the kill, so the file is what the frozen engine wrote (ELECTRON-3).
    this.stallEvidence = this.readStall();
    // Reported once per session: the first stop is an incident like a crash (its one event); a
    // later one is only a breadcrumb, so a machine that keeps suspending it is not a flood.
    this.stallRepeat = this.stallReported;
    this.stallReported = true;
    // Wedged again and again is not worth restarting for good: a fourth stop within 10 minutes of
    // three restarts for the same cause gives up, and the person has Restart engine.
    const now = Date.now();
    this.heartbeatKills = [...this.heartbeatKills.filter((at) => now - at < HEARTBEAT_GIVE_UP_WINDOW_MS), now];
    this.stallGiveUp = this.heartbeatKills.length > HEARTBEAT_RESTARTS_BEFORE_GIVING_UP;
    stopProcessTree(child, { force: true });
    // A tree that will not die (an exit that never comes) must not leave the engine neither up nor
    // restarting: after a grace, it is treated as gone.
    const grace = setTimeout(() => this.childGone(child, null, "SIGKILL"), HEARTBEAT_KILL_GRACE_MS);
    grace.unref?.();
    child.once("exit", () => clearTimeout(grace));
  }

  /**
   * Bring a crashed engine back, up to `MAX_RESTART_ATTEMPTS` times (DEC-028).
   *
   * Each attempt waits longer than the last: an engine that dies instantly on
   * start would otherwise be respawned as fast as the machine allows.
   */
  private async scheduleRestart(): Promise<void> {
    const generation = this.generation;
    if (this.restartAttempts >= MAX_RESTART_ATTEMPTS) {
      this.reconnecting = false;
      this.changed();
      // Not silent any more: the incident's one event (REPORT-05).
      this.incidents.gaveUp(
        `the engine did not stay up after ${MAX_RESTART_ATTEMPTS} restarts`,
        this.outputTail(),
      );
      return;
    }
    const backoff = this.options.restartBackoffMs ?? RESTART_BACKOFF_MS;
    const delay = backoff[this.restartAttempts] ?? backoff.at(-1) ?? 4000;
    this.restartAttempts += 1;
    this.reconnecting = true;
    this.changed();
    this.incidents.restarting(this.restartAttempts, delay);

    await new Promise<void>((resolve) => {
      this.wakeRestart = resolve;
      this.restartTimer = setTimeout(resolve, delay);
      // A pending restart must not keep the process alive; `stop()` and `restart()` also end it.
      this.restartTimer.unref?.();
    });
    this.restartTimer = null;
    this.wakeRestart = null;
    // `stop()` or the user's Restart ended the wait, and owns what happens next.
    if (this.stopRequested || generation !== this.generation) return;

    const status = await this.start(undefined, true);
    if (this.stopRequested || generation !== this.generation) return;
    this.reconnecting = false;
    this.changed();
    if (status.connected) {
      // Healthy again: the next crash gets a full set of attempts of its own,
      // rather than inheriting the count from an unrelated failure.
      this.restartAttempts = 0;
    } else {
      // Tries again, or, with the attempts spent, gives up and says so.
      void this.scheduleRestart();
    }
  }

  /**
   * Start the engine again at the user's request, from the status strip.
   *
   * Resets the attempt counter: this is a deliberate act, not a continuation
   * of the automatic attempts that already gave up.
   */
  async restart(token?: MaintenanceToken): Promise<EngineStatus> {
    if (this.maintenance && (!token || token !== this.maintenanceToken)) return this.getStatus();
    // Ends a restart that is waiting, and makes one that is starting stand down when it finishes.
    this.generation += 1;
    this.endBackoff();
    this.restartAttempts = 0;
    this.heartbeatKills = [];
    this.reconnecting = false;
    const status = await this.start(token);
    this.changed();
    return status;
  }

  /** Ends the wait of an automatic restart that is in its backoff, if there is one. */
  private endBackoff(): void {
    if (this.restartTimer) clearTimeout(this.restartTimer);
    this.restartTimer = null;
    const wake = this.wakeRestart;
    this.wakeRestart = null;
    wake?.();
  }

  /**
   * Stop the engine, for good until the next `start()`: any restart waiting or starting stands down.
   *
   * An incident still open is dropped, unsent: see the comment in `processWatch.ts`.
   */
  async stop(): Promise<void> {
    this.stopRequested = true;
    this.generation += 1;
    this.endBackoff();
    this.reconnecting = false;
    this.incidents.abandon();
    await this.killChild();
    this.changed();
  }

  /** Kill the child and wait for it (or two seconds). What `launch()` and `stop()` both need. */
  private async killChild(): Promise<void> {
    this.stopHeartbeat();
    if (!this.child) return;
    const proc = this.child;
    this.child = null;
    // The tree, not the process: a packaged engine on Windows is a bootloader
    // whose child outlived it, holding the port and the database (CLEAN-14).
    stopProcessTree(proc);
    await new Promise<void>((resolve) => {
      // The force-kill is for an engine still running after two seconds: once it exited, its
      // process number may belong to another program (taskkill /T /F would kill that).
      let exited = (proc.exitCode ?? null) !== null || (proc.signalCode ?? null) !== null;
      if (exited) {
        resolve();
        return;
      }
      const timer = setTimeout(() => {
        if (!exited) stopProcessTree(proc, { force: true });
        resolve();
      }, 2000);
      proc.once("exit", () => {
        exited = true;
        clearTimeout(timer);
        resolve();
      });
    });
  }

  /** What an incident's attachment is made from. */
  private stallFilePath(): string | null {
    try {
      return this.options.stallFile?.() ?? null;
    } catch {
      return null;
    }
  }

  /** What the engine's stall file holds now; `dump` null when there is no dump in it. Never throws. */
  private readStall(): StallEvidence {
    return { dump: readStallDump(this.stallFilePath(), this.stallToken) };
  }

  /** A fresh mark for the next launch, so a dump an older engine writes is never read as its own. */
  private newStallToken(): string {
    this.stallToken = crypto.randomUUID().replace(/-/g, "");
    return this.stallToken;
  }

  private outputTail(): OutputTail {
    return this.recentOutput();
  }

  getStatus(): EngineStatus {
    // `startup` covers the gap in `launch()` between killing the old child and spawning the new one.
    if ((this.retryingStart || this.startup) && !this.child && !this.stopRequested) {
      return {
        connected: false,
        starting: true,
        error: "Starting",
        reconnecting: this.reconnecting,
        restartAttempts: this.restartAttempts,
      };
    }
    if (!this.port || !this.child) {
      return {
        connected: false,
        error: this.maintenance ? "Restoring" : this.reconnecting ? "Reconnecting" : "Engine not running",
        reconnecting: this.reconnecting,
        restartAttempts: this.restartAttempts,
      };
    }
    // A child that has not answered `/health` yet is not something to send a
    // request to, and saying so is the difference between a strip a person can
    // trust and one that was connected for ten seconds before anything worked.
    if (!this.healthy) {
      return {
        connected: false,
        starting: true,
        error: "Starting",
        reconnecting: this.reconnecting,
        restartAttempts: this.restartAttempts,
      };
    }
    return {
      connected: true,
      version: this.version,
      sessionId: this.sessionId,
      reconnecting: false,
      restartAttempts: this.restartAttempts,
    };
  }

  private client(): EngineClient {
    if (!this.port || !this.token) {
      throw new Error("Engine not running");
    }
    return new EngineClient(this.port, this.token, this.sessionId);
  }

  /**
   * A client, once any start in flight has finished.
   *
   * Waiting is bounded: by the start itself when it is quick, and by `READY_HOLD_MS` when it is
   * slow (the wait for a slow engine can run for minutes, ELECTRON-9). Past that the request fails
   * as "Engine not running", which the renderer already treats as unavailable. A start that fails
   * leaves `client()` to report it, as it would have done without waiting.
   */
  private async readyClient(): Promise<EngineClient> {
    const deadline = Date.now() + (this.options.readyHoldMs ?? READY_HOLD_MS);
    while (this.startup) {
      const left = deadline - Date.now();
      if (left <= 0) throw new Error("Engine not running: it is still starting");
      let timer: NodeJS.Timeout | undefined;
      const timeout = new Promise<"timeout">((resolve) => {
        timer = setTimeout(() => resolve("timeout"), left);
        timer.unref?.();
      });
      const result = await Promise.race([this.startup.catch(() => undefined), timeout]);
      clearTimeout(timer);
      if (result === "timeout") throw new Error("Engine not running: it is still starting");
    }
    return this.client();
  }

  async searchLibrary(params: {
    q: string;
    limit?: number;
    offset?: number;
  }): Promise<LibrarySearchResponse> {
    return (await this.readyClient()).searchLibrary(params);
  }

  async browseLibrary(params: LibraryBrowseParams): Promise<LibrarySearchResponse> {
    return (await this.readyClient()).browseLibrary(params);
  }

  async getLibraryPlaylists(): Promise<LibraryPlaylistTree> {
    return (await this.readyClient()).getLibraryPlaylists();
  }

  async getLibraryFacet(params: {
    field: string;
    q?: string;
    playlistId?: number | null;
    filters?: FilterRuleSet | null;
    limit?: number;
    scope?: "collection" | "smart";
    collectionId?: number | null;
  }): Promise<LibraryFacet> {
    return (await this.readyClient()).getLibraryFacet(params);
  }

  async getLibraryQuickFacets(params: {
    q?: string;
    playlistId?: number | null;
    filters?: FilterRuleSet | null;
    scope?: "collection" | "smart";
    collectionId?: number | null;
  }): Promise<LibraryQuickFacets> {
    return (await this.readyClient()).getLibraryQuickFacets(params);
  }

  async getCompatibleKeys(params: { key: string }): Promise<CompatibleKeys> {
    return (await this.readyClient()).getCompatibleKeys(params);
  }

  async getKeysPopulation(params: { sources: KeySource[] }): Promise<KeysPopulation> {
    return (await this.readyClient()).getKeysPopulation(params);
  }

  async getLibraryFilterFields(): Promise<LibraryFilterVocabulary> {
    return (await this.readyClient()).getLibraryFilterFields();
  }

  async getLibraryTrack(params: { trackId: number }): Promise<LibraryTrackDetail> {
    return (await this.readyClient()).getLibraryTrack(params);
  }

  async getTrackArtwork(params: {
    trackId: number;
    size: ArtworkSize;
  }): Promise<Uint8Array | null> {
    return (await this.readyClient()).getTrackArtwork(params);
  }

  // CuePoint's own organization (ORG-08). One forward per client method:
  // `main.ts` calls this facade, and a method missing here is an
  // `undefined is not a function` in the packaged app that nothing
  // type-checks — which is why the contract test enumerates them.

  async getCollections(): Promise<CollectionTree> {
    return (await this.readyClient()).getCollections();
  }

  async getCollectionEntries(params: { collectionId: number; limit?: number; offset?: number }): Promise<CollectionEntryPage> {
    return (await this.readyClient()).getCollectionEntries(params);
  }

  async createCollection(params: { kind: "folder" | "collection"; name: string; parent_id?: number | null }): Promise<{ collection: CollectionNode }> {
    return (await this.readyClient()).createCollection(params);
  }

  async createCollectionFrom(params: { name: string; parent_id?: number | null; track_ids: number[] }): Promise<{ collection: CollectionNode }> {
    return (await this.readyClient()).createCollectionFrom(params);
  }

  async renameCollection(params: { id: number; name: string }): Promise<{ collection: CollectionNode }> {
    return (await this.readyClient()).renameCollection(params);
  }

  async moveCollection(params: { id: number; parent_id?: number | null; position?: number | null }): Promise<{ collection: CollectionNode }> {
    return (await this.readyClient()).moveCollection(params);
  }

  async deleteCollection(params: { id: number }): Promise<{ removed: CollectionSubtree }> {
    return (await this.readyClient()).deleteCollection(params);
  }

  async previewCollectionDelete(params: { id: number }): Promise<{ removes: CollectionSubtree }> {
    return (await this.readyClient()).previewCollectionDelete(params);
  }

  async addTracksToCollection(params: { collection_id: number; track_ids: number[] }): Promise<CollectionAdded> {
    return (await this.readyClient()).addTracksToCollection(params);
  }

  async insertTrackInCollection(
    params: Parameters<EngineClient["insertTrackInCollection"]>[0],
  ): Promise<{ entry: CollectionEntry }> {
    return (await this.readyClient()).insertTrackInCollection(params);
  }

  async removeCollectionEntries(params: { entry_ids: number[] }): Promise<{ removed: number }> {
    return (await this.readyClient()).removeCollectionEntries(params);
  }

  async reorderCollectionEntry(params: { entry_id: number; position: number }): Promise<{ entry: CollectionEntry }> {
    return (await this.readyClient()).reorderCollectionEntry(params);
  }

  async saveSmartCollection(params: { name: string; rules: FilterRuleSet; parent_id?: number | null; sort?: string | null; dir?: "asc" | "desc" | null }): Promise<{ collection: CollectionNode }> {
    return (await this.readyClient()).saveSmartCollection(params);
  }

  async updateSmartCollection(params: { id: number; rules: FilterRuleSet; sort?: string | null; dir?: "asc" | "desc" | null }): Promise<{ collection: CollectionNode }> {
    return (await this.readyClient()).updateSmartCollection(params);
  }

  async duplicateSmartCollection(params: { id: number; name?: string | null }): Promise<{ collection: CollectionNode }> {
    return (await this.readyClient()).duplicateSmartCollection(params);
  }

  async freezeSmartCollection(params: { id: number; name?: string | null }): Promise<FrozenCollection> {
    return (await this.readyClient()).freezeSmartCollection(params);
  }

  async getTags(): Promise<TagVocabulary> {
    return (await this.readyClient()).getTags();
  }

  async createTag(params: { name: string; category?: string | null; colour?: string | null }): Promise<{ tag: Tag }> {
    return (await this.readyClient()).createTag(params);
  }

  async updateTag(params: { id: number; name?: string; category?: string | null; colour?: string | null }): Promise<{ tag: Tag }> {
    return (await this.readyClient()).updateTag(params);
  }

  async deleteTag(params: { id: number }): Promise<{ untagged: number }> {
    return (await this.readyClient()).deleteTag(params);
  }

  async mergeTags(params: { source_id: number; target_id: number }): Promise<{ moved: number }> {
    return (await this.readyClient()).mergeTags(params);
  }

  async assignTag(params: { tag_id: number; track_ids: number[] }): Promise<{ changed: number; track_ids: number[] }> {
    return (await this.readyClient()).assignTag(params);
  }

  async unassignTag(params: { tag_id: number; track_ids: number[] }): Promise<{ changed: number; track_ids: number[] }> {
    return (await this.readyClient()).unassignTag(params);
  }

  async setTrackMetadata(params: { trackId: number; rating?: number | null; favorite?: boolean; notes?: string | null }): Promise<{ metadata: TrackMetadata }> {
    return (await this.readyClient()).setTrackMetadata(params);
  }

  async getTrackHistory(params: { trackId: number; limit?: number }): Promise<TrackHistory> {
    return (await this.readyClient()).getTrackHistory(params);
  }

  async applyBatch(params: { selection: BatchSelection; operation: BatchOperation }): Promise<BatchOutcome> {
    return (await this.readyClient()).applyBatch(params);
  }

  // Clean (CLEAN-11). One forward per client method, for ORG-08's reason: a
  // method missing here is a runtime failure nothing type-checks.

  async startCleanMatch(params: Parameters<EngineClient["startCleanMatch"]>[0]): Promise<MatchStarted> {
    return (await this.readyClient()).startCleanMatch(params);
  }

  async resumeCleanMatch(params: { job_id: string }): Promise<MatchStarted> {
    return (await this.readyClient()).resumeCleanMatch(params);
  }

  async getResumableMatches(): Promise<ResumableMatches> {
    return (await this.readyClient()).getResumableMatches();
  }

  async getTrackMatches(params: { trackId: number }): Promise<TrackMatches> {
    return (await this.readyClient()).getTrackMatches(params);
  }

  async getMatchCandidates(params: { attemptId: number }): Promise<AttemptCandidates> {
    return (await this.readyClient()).getMatchCandidates(params);
  }

  async getTrackFolder(params: { trackId: number }): Promise<TrackFolder> {
    return (await this.readyClient()).getTrackFolder(params);
  }

  async decideMatch(params: Parameters<EngineClient["decideMatch"]>[0]): Promise<DecisionOutcome> {
    return (await this.readyClient()).decideMatch(params);
  }

  async applyMatch(params: Parameters<EngineClient["applyMatch"]>[0]): Promise<ApplyOutcome> {
    return (await this.readyClient()).applyMatch(params);
  }

  async previewApplyMatch(params: Parameters<EngineClient["previewApplyMatch"]>[0]) {
    return (await this.readyClient()).previewApplyMatch(params);
  }

  async correctMatch(params: Parameters<EngineClient["correctMatch"]>[0]) {
    return (await this.readyClient()).correctMatch(params);
  }

  async correctMatches(params: Parameters<EngineClient["correctMatches"]>[0]) {
    return (await this.readyClient()).correctMatches(params);
  }

  async getMatchJobs(params?: Parameters<EngineClient["getMatchJobs"]>[0]) {
    return (await this.readyClient()).getMatchJobs(params);
  }

  async deleteMatchJobs(params: Parameters<EngineClient["deleteMatchJobs"]>[0]) {
    return (await this.readyClient()).deleteMatchJobs(params);
  }

  async getMatchReview(params?: Parameters<EngineClient["getMatchReview"]>[0]) {
    return (await this.readyClient()).getMatchReview(params);
  }

  async setMatchTicks(params: Parameters<EngineClient["setMatchTicks"]>[0]) {
    return (await this.readyClient()).setMatchTicks(params);
  }

  async getCandidateArtwork(params: Parameters<EngineClient["getCandidateArtwork"]>[0]) {
    return (await this.readyClient()).getCandidateArtwork(params);
  }

  async getCandidatePreview(params: Parameters<EngineClient["getCandidatePreview"]>[0]) {
    return (await this.readyClient()).getCandidatePreview(params);
  }

  async getCatalogPreview(params: Parameters<EngineClient["getCatalogPreview"]>[0]) {
    return (await this.readyClient()).getCatalogPreview(params);
  }

  async setTrackOverrides(
    params: Parameters<EngineClient["setTrackOverrides"]>[0],
  ): Promise<{ track: LibraryTrackRow }> {
    return (await this.readyClient()).setTrackOverrides(params);
  }

  async revertChange(params: { change_id: number }): Promise<{ revert: FieldRevert }> {
    return (await this.readyClient()).revertChange(params);
  }

  async searchMatch(params: Parameters<EngineClient["searchMatch"]>[0]) {
    return (await this.readyClient()).searchMatch(params);
  }

  async revertBatch(params: { batch_id: string; track_id?: number }): Promise<BatchRevertOutcome> {
    return (await this.readyClient()).revertBatch(params);
  }

  async startFileCheck(params: { selection: BatchSelection }): Promise<FileCheckStarted> {
    return (await this.readyClient()).startFileCheck(params);
  }

  async startFileFind(params: {
    folder: string;
    selection: BatchSelection;
  }): Promise<FileCheckStarted> {
    return (await this.readyClient()).startFileFind(params);
  }

  async startDuplicateScan(
    params?: Parameters<EngineClient["startDuplicateScan"]>[0],
  ): Promise<DuplicateScanStarted> {
    return (await this.readyClient()).startDuplicateScan(params);
  }

  async getDuplicateGroups(
    params?: Parameters<EngineClient["getDuplicateGroups"]>[0],
  ): Promise<DuplicateGroupList> {
    return (await this.readyClient()).getDuplicateGroups(params);
  }

  async dismissDuplicateGroup(params: { group_id: number }): Promise<{ group: DuplicateGroup }> {
    return (await this.readyClient()).dismissDuplicateGroup(params);
  }

  async restoreDuplicateGroup(params: { group_id: number }): Promise<{ group: DuplicateGroup }> {
    return (await this.readyClient()).restoreDuplicateGroup(params);
  }

  async keepDuplicateTrack(params: { group_id: number; track_id: number }): Promise<DuplicateKept> {
    return (await this.readyClient()).keepDuplicateTrack(params);
  }

  async getLibraryPending(): Promise<LibraryPending> {
    return (await this.readyClient()).getLibraryPending();
  }

  async startArtworkScan(
    params: Parameters<EngineClient["startArtworkScan"]>[0],
  ): Promise<ArtworkScanStarted> {
    return (await this.readyClient()).startArtworkScan(params);
  }

  async previewTagWrite(
    params: Parameters<EngineClient["previewTagWrite"]>[0],
  ): Promise<TagPreviewOutcome> {
    return (await this.readyClient()).previewTagWrite(params);
  }

  async startTagWrite(
    params: Parameters<EngineClient["startTagWrite"]>[0],
  ): Promise<TagWriteStarted> {
    return (await this.readyClient()).startTagWrite(params);
  }

  async countTagPreview(
    params: Parameters<EngineClient["countTagPreview"]>[0],
  ): Promise<TagCountOutcome> {
    return (await this.readyClient()).countTagPreview(params);
  }

  async previewSync(
    params: Parameters<EngineClient["previewSync"]>[0],
  ): Promise<TagPreviewOutcome> {
    return (await this.readyClient()).previewSync(params);
  }

  async startSync(
    params: Parameters<EngineClient["startSync"]>[0],
  ): Promise<TagWriteStarted> {
    return (await this.readyClient()).startSync(params);
  }

  async getCleanPlaylists(): Promise<CleanPlaylists> {
    return (await this.readyClient()).getCleanPlaylists();
  }

  async startTagRestore(
    params: Parameters<EngineClient["startTagRestore"]>[0],
  ): Promise<TagRestoreStarted> {
    return (await this.readyClient()).startTagRestore(params);
  }

  async getTagWrites(params: Parameters<EngineClient["getTagWrites"]>[0]): Promise<TagWriteRecord> {
    return (await this.readyClient()).getTagWrites(params);
  }

  async getLibraryHealth(): Promise<LibraryHealth> {
    return (await this.readyClient()).getLibraryHealth();
  }

  async getStatisticsPlays(
    params?: Parameters<EngineClient["getStatisticsPlays"]>[0],
  ): Promise<StatisticsPlays> {
    return (await this.readyClient()).getStatisticsPlays(params);
  }

  async getStatisticsSpreads(
    params?: Parameters<EngineClient["getStatisticsSpreads"]>[0],
  ): Promise<StatisticsSpreads> {
    return (await this.readyClient()).getStatisticsSpreads(params);
  }

  async getStatisticsHealth(
    params?: Parameters<EngineClient["getStatisticsHealth"]>[0],
  ): Promise<StatisticsHealth> {
    return (await this.readyClient()).getStatisticsHealth(params);
  }

  async exportReviewList(
    params: Parameters<EngineClient["exportReviewList"]>[0],
  ): Promise<ReviewExportResult> {
    return (await this.readyClient()).exportReviewList(params);
  }

  async previewRekordboxExport(
    params: Parameters<EngineClient["previewRekordboxExport"]>[0],
  ): Promise<RekordboxExportPreviewAnswer> {
    return (await this.readyClient()).previewRekordboxExport(params);
  }

  async startRekordboxExport(
    params: Parameters<EngineClient["startRekordboxExport"]>[0],
  ): Promise<RekordboxExportStartAnswer> {
    return (await this.readyClient()).startRekordboxExport(params);
  }

  async getRekordboxExportHistory(
    params?: Parameters<EngineClient["getRekordboxExportHistory"]>[0],
  ): Promise<RekordboxExportHistory> {
    return (await this.readyClient()).getRekordboxExportHistory(params);
  }

  // Discover (DISCOVER-09): forwarded one by one, as every method is.
  async getDiscoverOptions(): Promise<DiscoverAnswer<DiscoverOptions>> {
    return (await this.readyClient()).getDiscoverOptions();
  }

  async listDiscoveryRuns(
    params?: Parameters<EngineClient["listDiscoveryRuns"]>[0],
  ): Promise<DiscoverAnswer<DiscoverRunList>> {
    return (await this.readyClient()).listDiscoveryRuns(params);
  }

  async getDiscoveryRun(
    params: Parameters<EngineClient["getDiscoveryRun"]>[0],
  ): Promise<DiscoverAnswer<DiscoverRunHeader>> {
    return (await this.readyClient()).getDiscoveryRun(params);
  }

  async getDiscoveryRunTracks(
    params: Parameters<EngineClient["getDiscoveryRunTracks"]>[0],
  ): Promise<DiscoverAnswer<DiscoverRunTracksPage>> {
    return (await this.readyClient()).getDiscoveryRunTracks(params);
  }

  async getDiscoveryRunGroups(
    params: Parameters<EngineClient["getDiscoveryRunGroups"]>[0],
  ): Promise<DiscoverAnswer<DiscoverRunGroups>> {
    return (await this.readyClient()).getDiscoveryRunGroups(params);
  }

  async getDiscoveryGroupTracks(
    params: Parameters<EngineClient["getDiscoveryGroupTracks"]>[0],
  ): Promise<DiscoverAnswer<DiscoverRunTracksPage>> {
    return (await this.readyClient()).getDiscoveryGroupTracks(params);
  }

  async getDiscoveryGroupSummary(
    params: Parameters<EngineClient["getDiscoveryGroupSummary"]>[0],
  ): Promise<DiscoverAnswer<DiscoverGroupSummary>> {
    return (await this.readyClient()).getDiscoveryGroupSummary(params);
  }

  async getDiscoveryGroupArt(
    params: Parameters<EngineClient["getDiscoveryGroupArt"]>[0],
  ): Promise<Uint8Array | null> {
    return (await this.readyClient()).getDiscoveryGroupArt(params);
  }

  async getDiscoveryTrackArt(
    params: Parameters<EngineClient["getDiscoveryTrackArt"]>[0],
  ): Promise<Uint8Array | null> {
    return (await this.readyClient()).getDiscoveryTrackArt(params);
  }

  async getDiscoveryEntityArt(
    params: Parameters<EngineClient["getDiscoveryEntityArt"]>[0],
  ): Promise<Uint8Array | null> {
    return (await this.readyClient()).getDiscoveryEntityArt(params);
  }

  async getBeatportPlaylists(): Promise<DiscoverAnswer<BeatportPlaylists>> {
    return (await this.readyClient()).getBeatportPlaylists();
  }

  async startDiscoveryRun(
    params?: Parameters<EngineClient["startDiscoveryRun"]>[0],
  ): Promise<DiscoverAnswer<DiscoverJobStarted>> {
    return (await this.readyClient()).startDiscoveryRun(params);
  }

  async continueDiscoveryRun(
    params: Parameters<EngineClient["continueDiscoveryRun"]>[0],
  ): Promise<DiscoverAnswer<DiscoverJobStarted>> {
    return (await this.readyClient()).continueDiscoveryRun(params);
  }

  async deleteDiscoveryRun(
    params: Parameters<EngineClient["deleteDiscoveryRun"]>[0],
  ): Promise<DiscoverAnswer<DiscoverRunDeleted>> {
    return (await this.readyClient()).deleteDiscoveryRun(params);
  }

  async getWantlist(
    params?: Parameters<EngineClient["getWantlist"]>[0],
  ): Promise<DiscoverAnswer<WantlistPage>> {
    return (await this.readyClient()).getWantlist(params);
  }

  async addToWantlist(
    params: Parameters<EngineClient["addToWantlist"]>[0],
  ): Promise<DiscoverAnswer<WantlistChange>> {
    return (await this.readyClient()).addToWantlist(params);
  }

  async removeFromWantlist(
    params: Parameters<EngineClient["removeFromWantlist"]>[0],
  ): Promise<DiscoverAnswer<WantlistChange>> {
    return (await this.readyClient()).removeFromWantlist(params);
  }

  async setWantlistNote(
    params: Parameters<EngineClient["setWantlistNote"]>[0],
  ): Promise<DiscoverAnswer<WantlistChange>> {
    return (await this.readyClient()).setWantlistNote(params);
  }

  async setWantlistBought(
    params: Parameters<EngineClient["setWantlistBought"]>[0],
  ): Promise<DiscoverAnswer<WantlistChange>> {
    return (await this.readyClient()).setWantlistBought(params);
  }

  async startBeatportPlaylistPush(
    params: Parameters<EngineClient["startBeatportPlaylistPush"]>[0],
  ): Promise<DiscoverAnswer<DiscoverJobStarted>> {
    return (await this.readyClient()).startBeatportPlaylistPush(params);
  }

  async getDiscoverLists(
    params?: Parameters<EngineClient["getDiscoverLists"]>[0],
  ): Promise<DiscoverAnswer<DiscoverLists>> {
    return (await this.readyClient()).getDiscoverLists(params);
  }

  async createDiscoverList(
    params: Parameters<EngineClient["createDiscoverList"]>[0],
  ): Promise<DiscoverAnswer<DiscoverList>> {
    return (await this.readyClient()).createDiscoverList(params);
  }

  async updateDiscoverList(
    params: Parameters<EngineClient["updateDiscoverList"]>[0],
  ): Promise<DiscoverAnswer<DiscoverList>> {
    return (await this.readyClient()).updateDiscoverList(params);
  }

  async deleteDiscoverList(
    params: Parameters<EngineClient["deleteDiscoverList"]>[0],
  ): Promise<DiscoverAnswer<DiscoverListDeleted>> {
    return (await this.readyClient()).deleteDiscoverList(params);
  }

  async startBeatportResolve(): Promise<DiscoverAnswer<DiscoverJobStarted>> {
    return (await this.readyClient()).startBeatportResolve();
  }

  async getFollows(
    params?: Parameters<EngineClient["getFollows"]>[0],
  ): Promise<DiscoverAnswer<FollowsList>> {
    return (await this.readyClient()).getFollows(params);
  }

  async searchFollows(
    params: Parameters<EngineClient["searchFollows"]>[0],
  ): Promise<DiscoverAnswer<FollowSearch>> {
    return (await this.readyClient()).searchFollows(params);
  }

  async getFollowSuggestions(
    params?: Parameters<EngineClient["getFollowSuggestions"]>[0],
  ): Promise<DiscoverAnswer<FollowSuggestions>> {
    return (await this.readyClient()).getFollowSuggestions(params);
  }

  async getFollowFeed(
    params?: Parameters<EngineClient["getFollowFeed"]>[0],
  ): Promise<DiscoverAnswer<FollowFeed>> {
    return (await this.readyClient()).getFollowFeed(params);
  }

  async addFollow(
    params: Parameters<EngineClient["addFollow"]>[0],
  ): Promise<DiscoverAnswer<FollowChange>> {
    return (await this.readyClient()).addFollow(params);
  }

  async removeFollow(
    params: Parameters<EngineClient["removeFollow"]>[0],
  ): Promise<DiscoverAnswer<FollowChange>> {
    return (await this.readyClient()).removeFollow(params);
  }

  async markFollowsSeen(
    params?: Parameters<EngineClient["markFollowsSeen"]>[0],
  ): Promise<DiscoverAnswer<FollowSeenChange>> {
    return (await this.readyClient()).markFollowsSeen(params);
  }

  async startFollowsCheck(
    params?: Parameters<EngineClient["startFollowsCheck"]>[0],
  ): Promise<DiscoverAnswer<DiscoverJobStarted>> {
    return (await this.readyClient()).startFollowsCheck(params);
  }

  async getEntityPage(
    params: Parameters<EngineClient["getEntityPage"]>[0],
  ): Promise<DiscoverAnswer<EntityPage>> {
    return (await this.readyClient()).getEntityPage(params);
  }

  async getEntityBeatport(
    params: Parameters<EngineClient["getEntityBeatport"]>[0],
  ): Promise<DiscoverAnswer<EntityBeatportHalf>> {
    return (await this.readyClient()).getEntityBeatport(params);
  }

  async getSimilarTracks(
    params: Parameters<EngineClient["getSimilarTracks"]>[0],
  ): Promise<DiscoverAnswer<SimilarTracks>> {
    return (await this.readyClient()).getSimilarTracks(params);
  }

  // A Set (PREP-08): forwarded one by one, as every method is.
  async getSetPlan(
    params: Parameters<EngineClient["getSetPlan"]>[0],
  ): Promise<SetAnswer<SetPlan>> {
    return (await this.readyClient()).getSetPlan(params);
  }

  async getSetEntries(
    params: Parameters<EngineClient["getSetEntries"]>[0],
  ): Promise<SetAnswer<SetEntries>> {
    return (await this.readyClient()).getSetEntries(params);
  }

  async getSetAnalysis(
    params: Parameters<EngineClient["getSetAnalysis"]>[0],
  ): Promise<SetAnswer<SetAnalysis>> {
    return (await this.readyClient()).getSetAnalysis(params);
  }

  async getSetSuggestions(
    params: Parameters<EngineClient["getSetSuggestions"]>[0],
  ): Promise<SetAnswer<SetSuggestions>> {
    return (await this.readyClient()).getSetSuggestions(params);
  }

  async getSetListText(
    params: Parameters<EngineClient["getSetListText"]>[0],
  ): Promise<SetAnswer<SetListText>> {
    return (await this.readyClient()).getSetListText(params);
  }

  async createSet(
    params: Parameters<EngineClient["createSet"]>[0],
  ): Promise<SetAnswer<SetCreated>> {
    return (await this.readyClient()).createSet(params);
  }

  async createSetFrom(
    params: Parameters<EngineClient["createSetFrom"]>[0],
  ): Promise<SetAnswer<SetCreatedFrom>> {
    return (await this.readyClient()).createSetFrom(params);
  }

  async duplicateSet(
    params: Parameters<EngineClient["duplicateSet"]>[0],
  ): Promise<SetAnswer<SetCreated>> {
    return (await this.readyClient()).duplicateSet(params);
  }

  async setSetNotes(
    params: Parameters<EngineClient["setSetNotes"]>[0],
  ): Promise<SetAnswer<SetNotesChanged>> {
    return (await this.readyClient()).setSetNotes(params);
  }

  async createSetChapter(
    params: Parameters<EngineClient["createSetChapter"]>[0],
  ): Promise<SetAnswer<SetChapterChanged>> {
    return (await this.readyClient()).createSetChapter(params);
  }

  async updateSetChapter(
    params: Parameters<EngineClient["updateSetChapter"]>[0],
  ): Promise<SetAnswer<SetChapterChanged>> {
    return (await this.readyClient()).updateSetChapter(params);
  }

  async moveSetChapter(
    params: Parameters<EngineClient["moveSetChapter"]>[0],
  ): Promise<SetAnswer<SetChapterChanged>> {
    return (await this.readyClient()).moveSetChapter(params);
  }

  async deleteSetChapter(
    params: Parameters<EngineClient["deleteSetChapter"]>[0],
  ): Promise<SetAnswer<SetChapterDeleted>> {
    return (await this.readyClient()).deleteSetChapter(params);
  }

  async splitSetChapter(
    params: Parameters<EngineClient["splitSetChapter"]>[0],
  ): Promise<SetAnswer<SetChapterChanged>> {
    return (await this.readyClient()).splitSetChapter(params);
  }

  async moveSetEntry(
    params: Parameters<EngineClient["moveSetEntry"]>[0],
  ): Promise<SetAnswer<SetEntryMoved>> {
    return (await this.readyClient()).moveSetEntry(params);
  }

  async setSetEntryTimes(
    params: Parameters<EngineClient["setSetEntryTimes"]>[0],
  ): Promise<SetAnswer<SetEntryPlanChanged>> {
    return (await this.readyClient()).setSetEntryTimes(params);
  }

  async setSetEntryNote(
    params: Parameters<EngineClient["setSetEntryNote"]>[0],
  ): Promise<SetAnswer<SetEntryPlanChanged>> {
    return (await this.readyClient()).setSetEntryNote(params);
  }

  async acknowledgeSetWarning(
    params: Parameters<EngineClient["acknowledgeSetWarning"]>[0],
  ): Promise<SetAnswer<SetAcknowledged>> {
    return (await this.readyClient()).acknowledgeSetWarning(params);
  }

  async unacknowledgeSetWarning(
    params: Parameters<EngineClient["unacknowledgeSetWarning"]>[0],
  ): Promise<SetAnswer<SetUnacknowledged>> {
    return (await this.readyClient()).unacknowledgeSetWarning(params);
  }

  async saveSetList(
    params: Parameters<EngineClient["saveSetList"]>[0],
  ): Promise<SetAnswer<SetListSave>> {
    return (await this.readyClient()).saveSetList(params);
  }

  // The waveform analysis (WAVE-03).
  async getWaveformAnalysis(): Promise<WaveformAnswer<WaveformAnalysisStatus>> {
    return (await this.readyClient()).getWaveformAnalysis();
  }

  async pauseWaveformAnalysis(): Promise<WaveformAnswer<WaveformAnalysisStatus>> {
    return (await this.readyClient()).pauseWaveformAnalysis();
  }

  async resumeWaveformAnalysis(): Promise<WaveformAnswer<WaveformAnalysisStatus>> {
    return (await this.readyClient()).resumeWaveformAnalysis();
  }

  // The waveforms themselves, requests and "Delete waveform data" (WAVE-05).
  async getWaveforms(
    params: Parameters<EngineClient["getWaveforms"]>[0],
  ): Promise<WaveformAnswer<WaveformBatch>> {
    return (await this.readyClient()).getWaveforms(params);
  }

  async requestWaveforms(
    params: Parameters<EngineClient["requestWaveforms"]>[0],
  ): Promise<WaveformAnswer<WaveformsRequested>> {
    return (await this.readyClient()).requestWaveforms(params);
  }

  async getWaveformDetail(
    params: Parameters<EngineClient["getWaveformDetail"]>[0],
  ): Promise<WaveformAnswer<WaveformDetail>> {
    return (await this.readyClient()).getWaveformDetail(params);
  }

  async requestWaveformDetail(
    params: Parameters<EngineClient["requestWaveformDetail"]>[0],
  ): Promise<WaveformAnswer<WaveformDetailRequested>> {
    return (await this.readyClient()).requestWaveformDetail(params);
  }

  async deleteWaveformData(): Promise<WaveformAnswer<WaveformDataDeletion>> {
    return (await this.readyClient()).deleteWaveformData();
  }

  async startLibraryImport(params: {
    xml_path: string;
  }): Promise<LibraryImportStarted> {
    return (await this.readyClient()).startLibraryImport(params);
  }

  async startLibraryRefreshPreview(params?: {
    xml_path?: string;
    force?: boolean;
  }): Promise<LibraryRefreshStarted> {
    return (await this.readyClient()).startLibraryRefreshPreview(params);
  }

  async startLibraryRefreshApply(params: {
    diff_id: string;
    confirm_references?: boolean;
  }): Promise<LibraryRefreshStarted> {
    return (await this.readyClient()).startLibraryRefreshApply(params);
  }

  async getLibrarySummary(): Promise<LibrarySummary> {
    return (await this.readyClient()).getLibrarySummary();
  }

  async getRecentActivity(params?: {
    limit?: number;
    type?: string;
  }): Promise<ActivityFeed> {
    return (await this.readyClient()).getRecentActivity(params);
  }

  async listJobs(params?: {
    state?: "active" | "all";
    limit?: number;
  }): Promise<EngineJobList> {
    return (await this.readyClient()).listJobs(params);
  }

  async getJob(jobId: string): Promise<Record<string, unknown>> {
    return (await this.readyClient()).getJob(jobId);
  }

  async getJobResults(jobId: string): Promise<{
    id: string;
    state: string;
    /** What the job produced, for a job that produces something. */
    result?: Record<string, unknown>;
  }> {
    return (await this.readyClient()).getJobResults(jobId);
  }

  async listBackups(): Promise<BackupList> {
    return (await this.readyClient()).listBackups();
  }

  async getLibraryStatus(): Promise<LibraryStatus> {
    return (await this.readyClient()).getLibraryStatus();
  }

  async startIntegrityCheck(): Promise<{ state: string; finishedAt: string | null }> {
    return (await this.readyClient()).startIntegrityCheck();
  }

  async recheckLibrary(): Promise<void> {
    return (await this.readyClient()).recheckLibrary();
  }

  async createBackup(): Promise<BackupEntry> {
    return (await this.readyClient()).createBackup();
  }

  async cancelJob(jobId: string): Promise<{ id: string; state: string }> {
    return (await this.readyClient()).cancelJob(jobId);
  }

  async getBeatportTokenStatus(): Promise<BeatportTokenStatusWire> {
    return (await this.readyClient()).getBeatportTokenStatus();
  }

  async setBeatportToken(token: string): Promise<BeatportTokenStatusWire> {
    return (await this.readyClient()).setBeatportToken(token);
  }

  /** Main only: hold the Beatport sign-in token in the engine's memory (`null` forgets it). */
  async setBeatportSessionToken(
    token: string | null,
    expiresAt?: string | null,
  ): Promise<BeatportTokenStatusWire> {
    return (await this.readyClient()).setBeatportSessionToken(token, expiresAt);
  }

  /** Main only: the token the config key held, for the one-time move into secure storage. */
  async takeLegacyBeatportToken(): Promise<{ token: string | null }> {
    return (await this.readyClient()).takeLegacyBeatportToken();
  }

  async testBeatportToken(body?: {
    token?: string;
  }): Promise<{ ok: boolean; message: string; reason?: "missing" | "rejected" | "unreachable" }> {
    return (await this.readyClient()).testBeatportToken(body);
  }

  async exportSupportBundle(body: {
    output_dir: string;
    include_logs?: boolean;
    include_config?: boolean;
    sanitize?: boolean;
  }) {
    return (await this.readyClient()).exportSupportBundle(body);
  }

  async getLogsDir(): Promise<{ logs_dir: string }> {
    return (await this.readyClient()).getLogsDir();
  }

  async getCuepointLog(body?: {
    level?: string;
    search?: string;
    tailLines?: number;
    maxBytes?: number;
    sanitize?: boolean;
  }) {
    return (await this.readyClient()).getCuepointLog(body);
  }

  async clearCuepointLogs(): Promise<{ ok: boolean }> {
    return (await this.readyClient()).clearCuepointLogs();
  }

  async setErrorReporting(enabled: boolean): Promise<{ enabled: boolean }> {
    return (await this.readyClient()).setErrorReporting(enabled);
  }

  async clearCuepointCache(): Promise<{ ok: boolean }> {
    return (await this.readyClient()).clearCuepointCache();
  }

  subscribeJobEvents(jobId: string, senderId: number, sender: WebContents): () => void {
    const key = `${senderId}:${jobId}`;

    // Join the stream if one is already open for this job. Events are
    // broadcast to the renderer, which fans them out to every listener, so a
    // second stream would only duplicate frames — and opening one used to
    // cancel the first.
    const open = this.jobStreams.get(key);
    if (open) {
      open.refs += 1;
      return () => this.unsubscribeJobEvents(jobId, senderId);
    }

    const abort = new AbortController();
    const entry = { abort, refs: 1 };
    this.jobStreams.set(key, entry);
    // A stream main aborted (its last follower left) has no end to announce: the page already
    // dropped those listeners, and a newer stream for the same job may be using the same job id.
    const announceEnd = (): void => {
      if (!abort.signal.aborted && !sender.isDestroyed()) {
        sender.send("engine:jobEventEnd", { jobId });
      }
    };

    void this.readyClient()
      .then((client) => client.streamJobEvents(jobId, abort.signal, (event) => {
        if (!sender.isDestroyed()) {
          sender.send("engine:jobEvent", { jobId, event });
        }
      }))
      .then(announceEnd)
      .catch(announceEnd)
      .finally(() => {
        // The job reached a terminal state, so the stream is over for everyone
        // watching it however many of them there were. Only this stream's own entry: a newer
        // stream for the same job must stay findable.
        if (this.jobStreams.get(key) === entry) this.jobStreams.delete(key);
      });

    return () => this.unsubscribeJobEvents(jobId, senderId);
  }

  unsubscribeJobEvents(jobId: string, senderId: number): void {
    const key = `${senderId}:${jobId}`;
    const entry = this.jobStreams.get(key);
    if (!entry) return;
    entry.refs -= 1;
    // Only the last watcher leaving closes the stream. One watcher going away
    // must not blind the others.
    if (entry.refs > 0) return;
    entry.abort.abort();
    this.jobStreams.delete(key);
  }

  private pickPort(): Promise<number> {
    return new Promise((resolve, reject) => {
      const server = net.createServer();
      server.listen(0, "127.0.0.1", () => {
        const address = server.address();
        if (!address || typeof address === "string") {
          server.close();
          reject(new Error("Failed to allocate port"));
          return;
        }
        const port = address.port;
        server.close((err) => {
          if (err) reject(err);
          else resolve(port);
        });
      });
    });
  }

  /**
   * Ask `/health` until it answers or the budget runs out.
   *
   * Bounded by elapsed time rather than by a count of attempts, so the budget
   * says what it means and stays right if the poll interval changes. It also
   * stops early when the child has gone: an engine that exited is not going to
   * answer, and waiting out the whole budget for it would delay the restart
   * that should follow.
   */
  private async pollHealth(
    timeoutMs = HEALTH_TIMEOUT_MS,
    delayMs = HEALTH_POLL_MS,
    child: ChildProcess | null = this.child,
    seq: number = this.launchSeq,
  ): Promise<boolean> {
    if (!this.port) return false;
    const url = `http://127.0.0.1:${this.port}/health`;
    // A clock that does not jump: the wall clock leaps over sleep and would end the wait at once.
    let deadline = performance.now() + timeoutMs;
    let wakes = this.wakes;
    for (;;) {
      // Also when a restart has replaced the child this launch spawned: this poll would be asking
      // the old port for the whole budget, and its caller would never be told it had failed.
      if (!this.child || this.child !== child || seq !== this.launchSeq) return false;
      if (this.wakes !== wakes) {
        wakes = this.wakes;
        deadline = performance.now() + timeoutMs;
      }
      const over = performance.now() - deadline;
      if (over >= 0) {
        // Far past the end, more than a poll can run over: the computer may have slept, and the
        // wake may be told after the timers that fell due meanwhile have run.
        if (over <= delayMs + LATE_POLL_MS) return false;
        await new Promise((r) => setTimeout(r, WAKE_GRACE_MS));
        if (this.wakes === wakes) return false;
        continue;
      }
      // One ask never outlasts what is left of the budget (nor 10 s): an engine that accepts the
      // connection and never answers must not hold the wait, and so a restart, for good (HARDEN-05).
      const abort = new AbortController();
      const askTimer = setTimeout(() => abort.abort(), Math.max(1, Math.min(HEARTBEAT_TIMEOUT_MS, deadline - performance.now())));
      askTimer.unref?.();
      this.healthStats.attempts += 1;
      try {
        const res = await fetch(url, { signal: abort.signal });
        const body = res.ok ? ((await res.json()) as { version?: string }) : null;
        // The answer came from an engine, and a launch, that may have been replaced meanwhile.
        if (!this.child || this.child !== child || seq !== this.launchSeq) return false;
        if (body !== null) {
          this.version = body.version;
          this.healthy = true;
          this.healthyAt = performance.now();
          return true;
        }
        this.healthStats.other += 1;
      } catch (error) {
        if (this.child === child && seq === this.launchSeq) {
          // Aborted by our own timer: the port accepted the connection and nobody answered.
          // ECONNREFUSED: nothing listens on the port yet. Anything else is told apart.
          const code = (error as { cause?: { code?: unknown }; code?: unknown } | null) ?? {};
          const errorCode = code.cause?.code ?? code.code;
          if (abort.signal.aborted) this.healthStats.timedOut += 1;
          else if (errorCode === "ECONNREFUSED") this.healthStats.refused += 1;
          else this.healthStats.other += 1;
        }
      } finally {
        clearTimeout(askTimer);
      }
      await new Promise((r) => setTimeout(r, delayMs));
    }
  }
}

/**
 * The runtime preload, beside the bundle that asks for it.
 *
 * `electron/preload.cjs` ships next to `electron-dist/` in both layouts —
 * the source tree and `app.asar` (package.json's `build.files`) — so it is
 * found from the bundle's own folder. It used to be found from the repository
 * root, three folders up, which inside a packaged app is the install folder:
 * the path named nothing, the window got no `window.cuepoint`, and a packaged
 * build never reached its engine (found in CLEAN-14).
 */
export function resolvePreloadPath(bundleDir: string = __dirname): string {
  return path.join(bundleDir, "..", "electron", "preload.cjs");
}
