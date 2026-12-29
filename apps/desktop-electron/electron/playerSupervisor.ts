import { spawn as nodeSpawn, type ChildProcess } from "node:child_process";
import path from "node:path";

import {
  CROWD_METER_FILTERS,
  CROWD_METER_LABEL,
  MPV_OBSERVED_PROPERTIES,
  MpvClient,
  MpvTimeoutError,
  buildMpvArgs,
  createMpvSocketPath,
  type MpvEndFile,
  type MpvStartFile,
} from "./mpvClient";
import {
  resolvePlayerBinary,
  playerUnavailableReason,
  type ResolvePlayerBinaryOptions,
} from "./playerLaunch";
import { HEARTBEAT_TIMEOUT_MS, Heartbeat } from "./heartbeat";
import { findMissingDlls, type MissingDlls } from "./peImports";
import { IncidentTracker, capLine, type ProcessReporter } from "./processWatch";

/**
 * Owns the mpv process and mirrors its state (PLAYER-03, DEC-049, DEC-050).
 *
 * `EngineSupervisor` is the model — spawn a bundled binary, restart it a
 * bounded number of times with backoff, expose a status object the UI can
 * render, and fail visibly rather than silently — but two things are
 * deliberately different:
 *
 * **It starts lazily.** The engine is required for CuePoint to do anything; the
 * player is not. A session where nobody presses play never spawns a second
 * process, which is also what makes DEC-053's "the bar appears on first play"
 * honest rather than cosmetic.
 *
 * **It knows nothing about Electron.** `spawn` and the client are injectable
 * and no Electron module is imported, so the restart policy and the state
 * machine are testable without an Electron runtime. `EngineSupervisor` reaches
 * `app.isPackaged` through `engineLaunch`, which is exactly why it has no unit
 * tests; repeating that here would repeat the consequence.
 *
 * What it is *not*: a queue. It plays the file it is given and reports what
 * happened. Deciding what plays next is PLAYER-04's, per DEC-050.
 */

/**
 * How hard CuePoint tries to bring a dead player back.
 *
 * The same shape as the engine's bounded policy (DEC-028) and the same reason:
 * unlimited restarts hide a crash-looping process behind a flickering status.
 * Declared here rather than imported because `engineSupervisor` pulls in
 * Electron, which would drag this module's tests back into needing a runtime.
 */
const MAX_PLAYER_RESTART_ATTEMPTS = 3;
const PLAYER_RESTART_BACKOFF_MS = [1000, 2000, 4000];

/** How long to wait for mpv to create its socket before giving up. */
const PLAYER_CONNECT_ATTEMPTS = 25;
const PLAYER_CONNECT_RETRY_MS = 100;

/** The answer when a loader failure could not be diagnosed. */
const NO_MISSING_DLLS: MissingDlls = { missing: [], missingDelay: [] };

/** How long a polite shutdown gets before the process is killed. */
const PLAYER_QUIT_TIMEOUT_MS = 2000;

/**
 * Windows exit codes that mean the loader could not start mpv: STATUS_DLL_NOT_FOUND (0xC0000135)
 * and STATUS_INVALID_IMAGE_FORMAT (0xC000007B, "bad image"). Restarting cannot change either, so
 * the supervisor gives up at once (Sentry ELECTRON-5).
 */
export const UNRECOVERABLE_EXIT_CODES: ReadonlySet<number> = new Set([3221225781, 3221225595]);

/** What the user is told when the player cannot load a Windows component. */
export const PLAYER_MISSING_DLL_MESSAGE =
  "The audio player can't start on this PC because a Windows component it needs is missing. Reinstalling CuePoint, or updating Windows and the graphics driver, should fix this.";

/**
 * How long mpv must survive before a crash counts as a fresh problem.
 *
 * The attempt budget is not reset just because a start *succeeded*. mpv that
 * launches cleanly and then dies a moment later — failing to open an audio
 * device, say — starts successfully every single time, so resetting on start
 * would restart it forever and reproduce exactly the flickering, unbounded
 * loop the budget exists to prevent. Surviving this long is evidence it really
 * worked; anything shorter is a crash loop.
 */
/**
 * The audio output, as the user set it and as it actually is (PLAYER-11).
 *
 * Two pairs, not one, because they come apart: exclusive output can fail
 * because another application holds the device, and a chosen device can vanish
 * when its interface is unplugged. DEC-055 requires that neither is fatal, so
 * the player falls back — and a fallback that overwrote the user's choice would
 * quietly forget an interface that is merely asleep. What the user asked for is
 * kept; what is in use right now is reported alongside it.
 */
export interface AudioSettings {
  /** An mpv device name, or "auto" for the system default. */
  device: string;
  exclusive: boolean;
}

interface AudioState extends AudioSettings {
  /** The device actually in use, after any fallback. */
  activeDevice: string;
  /** Whether exclusive output is actually in force. */
  activeExclusive: boolean;
  /**
   * Whether this OS can do exclusive output at all.
   *
   * Linux has no equivalent (DEC-055), and a control that lies is worse than a
   * control that is disabled with a reason — so the renderer is told rather
   * than left to guess from a platform string it should not have.
   */
  exclusiveSupported: boolean;
}

interface AudioDevice {
  name: string;
  description: string;
}

const DEFAULT_AUDIO_SETTINGS: AudioSettings = { device: "auto", exclusive: false };

/** The device name that means "whatever the system is using". */
export const SYSTEM_DEFAULT_DEVICE = "auto";

/**
 * mpv's own words when it cannot open the audio output (PLAYER-11).
 *
 * Verified against the bundled build: a device that does not exist produces
 * `{"event":"end-file","reason":"error","file_error":"audio output
 * initialization failed"}`. It is deliberately *not* the same text as a file
 * that will not load ("loading failed"), which is what lets PLAYER-10's
 * skip-and-count and this step's fall-back-and-retry stay apart.
 */
export const AUDIO_INIT_FAILURE = "audio output initialization failed";

/**
 * Whether this platform has an exclusive-output mode at all (DEC-055).
 *
 * WASAPI exclusive on Windows and hog mode on macOS; Linux has no equivalent,
 * and PipeWire/PulseAudio deliberately do not offer one. The control is
 * disabled there with a reason rather than offered and quietly ignored.
 */
export function exclusiveOutputSupported(platform: string): boolean {
  return platform === "win32" || platform === "darwin";
}

/** Whether a failure reason from mpv is the audio output rather than the file. */
export function isAudioOutputFailure(reason: string | null | undefined): boolean {
  if (!reason) return false;
  return reason.toLowerCase().includes("audio output");
}

/** How many lines of mpv's own output are kept for diagnostics. */
export const PLAYER_OUTPUT_LINES = 50;

const PLAYER_STABLE_UPTIME_MS = 10_000;

/**
 * Minimum gap between pushes caused only by playback position.
 *
 * mpv reports `time-pos` continuously. Forwarding every change would push IPC
 * traffic at the renderer for the entire duration of every track, to move a
 * progress bar a few pixels. Anything that actually changes — paused, the
 * track, the sidecar's health — bypasses this and pushes at once.
 */
const POSITION_PUSH_INTERVAL_MS = 250;

/** At most 30 level readings a second go on to listeners; mpv produces about 18 a second. */
const LEVELS_PUSH_INTERVAL_MS = 33;
/** What silence, "-inf", a missing key or a reading that is not a number is reported as. */
const LEVELS_FLOOR_DB = -120;

/** One loudness reading of what is playing, in dB (0 is full scale). */
export interface PlayerLevels {
  rmsDb: number;
  peakDb: number;
  /** The playback position (seconds) the supervisor last knew when the reading went out. */
  position: number | null;
}

/** mpv sends dB as strings, and "-inf" for silence. */
function parseDb(value: unknown): number {
  // Number(null), Number("") and Number(" ") are 0, which would read as full scale.
  if (typeof value === "string" && value.trim() === "") return LEVELS_FLOOR_DB;
  if (typeof value !== "string" && typeof value !== "number") return LEVELS_FLOOR_DB;
  const n = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(n)) return LEVELS_FLOOR_DB;
  return Math.min(0, Math.max(LEVELS_FLOOR_DB, n));
}

interface PlayerStatus {
  /** A player binary exists and could be started. */
  available: boolean;
  /** The process is running right now. */
  running: boolean;
  /** A bounded restart is in progress (the status strip says "reconnecting"). */
  reconnecting: boolean;
  restartAttempts: number;
  /** Set when the player cannot be used, phrased for a person. */
  error?: string;
  /** Where the binary came from, for diagnostics. */
  source?: string;
}

interface PlaybackState {
  /** The file mpv was last asked to play, or null. */
  filePath: string | null;
  playing: boolean;
  paused: boolean;
  positionSeconds: number | null;
  durationSeconds: number | null;
  volume: number;
  muted: boolean;
}

export interface PlayerSnapshot {
  status: PlayerStatus;
  playback: PlaybackState;
  /** The output settings and what they actually resolved to (PLAYER-11). */
  audio: AudioState;
}

/** Playback failed for a reason the user should be told about. */
export class PlayerUnavailableError extends Error {
  readonly code = "player-unavailable";
  constructor(message: string) {
    super(message);
    this.name = "PlayerUnavailableError";
  }
}

interface PlayerSupervisorOptions extends Partial<ResolvePlayerBinaryOptions> {
  /** Injected in tests. */
  spawn?: typeof nodeSpawn;
  createClient?: (socketPath: string) => MpvClient;
  createSocketPath?: () => string;
  /** Extra mpv arguments (PLAYER-11 will supply audio device options). */
  mpvArgs?: readonly string[];
  connectAttempts?: number;
  connectRetryMs?: number;
  positionPushIntervalMs?: number;
  restartBackoffMs?: readonly number[];
  maxRestartAttempts?: number;
  stableUptimeMs?: number;
  /** Replaces the heartbeat's 15 s, 10 s and three misses; for tests. */
  heartbeat?: { intervalMs?: number; timeoutMs?: number; maxMisses?: number };
  /**
   * Where the player's incidents go (REPORT-05): an exit that was not asked for, each restart, and
   * giving up. `main.ts` passes `processReporter`; the supervisor never imports the Sentry SDK.
   * Absent, nothing is reported.
   */
  reporter?: ProcessReporter;
  /**
   * Names the DLLs a player that Windows could not load imports and cannot find (`peImports.ts`).
   * Replaced in tests; the default reads the executable's import tables.
   */
  findMissingDlls?: (exePath: string) => MissingDlls;
}

type SnapshotListener = (snapshot: PlayerSnapshot) => void;
type EndFileListener = (info: MpvEndFile) => void;
type StartFileListener = (info: MpvStartFile) => void;
type IdleListener = () => void;

const IDLE_PLAYBACK: PlaybackState = {
  filePath: null,
  playing: false,
  paused: false,
  positionSeconds: null,
  durationSeconds: null,
  volume: 100,
  muted: false,
};

/** How long a seek refused while a file opens waits for it to open. */
const OPENING_WAIT_MS = 5_000;
/** The second, longer wait for a pause mpv did not answer in its usual 5 s (ELECTRON-M). */
export const PAUSE_RETRY_TIMEOUT_MS = 10_000;
/** How many of mpv's last lines a pause that still got no answer reports. */
const PAUSE_REPORT_OUTPUT_LINES = 20;
/** How long after mpv answers a seek a `time-pos` far from the target is still held off. */
const SEEK_SETTLE_MS = 750;
/** A `time-pos` this close to the seek target counts as mpv having arrived. */
const SEEK_NEAR_S = 0.75;
/** The longest a pause waits for mpv's settled `time-pos` before using the position it had. */
const SETTLE_READ_MS = 150;

export class PlayerSupervisor {
  private child: ChildProcess | null = null;
  private client: MpvClient | null = null;
  private starting: Promise<void> | null = null;
  private stopping = false;
  private disposed = false;

  private restartAttempts = 0;
  private reconnecting = false;
  private restartTimer: NodeJS.Timeout | null = null;
  private gaveUpReason: string | null = null;
  /** Set by an exit code no restart can cure (a Windows loader failure); ends the restart loop at once. */
  private unrecoverableExit = false;
  /** When the current process last became usable, for the stable-uptime rule. */
  private startedAt = 0;
  /** When the current track was last given to mpv, 0 with none: a slow pause's report says how long after. */
  private trackLoadedAt = 0;
  /** The executable last spawned, for the diagnosis of a loader failure. */
  private lastBinaryPath: string | null = null;

  private playback: PlaybackState = { ...IDLE_PLAYBACK };
  private lastPushAt = Number.NEGATIVE_INFINITY;
  private pushTimer: NodeJS.Timeout | null = null;

  private readonly snapshotListeners = new Set<SnapshotListener>();
  private readonly endFileListeners = new Set<EndFileListener>();
  private readonly startFileListeners = new Set<StartFileListener>();
  private readonly idleListeners = new Set<IdleListener>();
  private readonly levelsListeners = new Set<(reading: PlayerLevels) => void>();
  private levelsOk = false;
  /** Clients the meter has been tried on; one try per mpv process. */
  private meteredClients = new WeakSet<MpvClient>();
  private lastLevelsAt = Number.NEGATIVE_INFINITY;
  private pendingLevels: { rmsDb: number; peakDb: number } | null = null;
  private levelsTimer: NodeJS.Timeout | null = null;
  /** mpv's own `idle-active`: it has nothing loaded and is playing nothing. */
  private idleActive = false;
  /**
   * Settles when the file the last `play` gave mpv has opened, or failed to.
   * Null when no file is opening. mpv refuses a seek until then.
   */
  private opening: Promise<void> | null = null;
  private opened: (() => void) | null = null;
  /** The playlist entry the current open waits on; see the `end-file` handler. */
  private openingEntryId: number | null | undefined = null;
  /**
   * Where the last seek was sent, held until mpv reports a position near it. A
   * `time-pos` sent before the seek can arrive after its reply and would put
   * the playhead back. `until` is infinite while the seek is in flight.
   */
  private seekTarget: { seconds: number; until: number } | null = null;
  /**
   * Set while the player is paused with its settled position pushed. mpv's
   * `time-pos` keeps moving for a moment after a pause (it follows the audio
   * device's buffer), and a push of it would nudge a playhead that has
   * stopped, so it is ignored until a resume, a seek or a new track.
   */
  private pauseHold = false;
  /** A pause is reading mpv's settled position; nothing is pushed until it has. */
  private pauseSettling = false;
  private pauseToken = 0;
  /** Counts the pauses and resumes asked for, so a load can tell one came while it was in flight. */
  private pauseRequests = 0;
  /** Hands a `time-pos` that arrives while a pause settles to that settle. */
  private pauseEvent: ((value: number) => void) | null = null;
  /** Counts `play` and `stopPlayback`, so a seek can tell its track was replaced. */
  private trackEpoch = 0;
  /** What the user asked for; see `AudioState`. */
  private audio: AudioSettings = { ...DEFAULT_AUDIO_SETTINGS };
  /** What is actually in use, which a fallback can pull away from it. */
  private activeAudio: AudioSettings = { ...DEFAULT_AUDIO_SETTINGS };
  /** The tail of mpv's own diagnostics; see `drainOutput`. */
  private output: string[] = [];

  /** What the player's exits and restarts add up to (`processWatch.ts`). */
  private readonly incidents: IncidentTracker;
  /** Ends an incident once a restarted player has stayed up (see `watchStable`). */
  private stableTimer: NodeJS.Timeout | null = null;
  /** Asks mpv for `idle-active` while it is up and calls it dead after three misses (HARDEN-05). */
  private heartbeat: Heartbeat | null = null;
  /** The child the heartbeat gave up on, so its exit is told as a stopped process, not a signal. */
  private stalledChild: ChildProcess | null = null;
  /** Whether a stopped (not exited) player has been reported this session: once. */
  private stallReported = false;
  /** The stall now being handled is not the session's first, so it is a breadcrumb only. */
  private stallRepeat = false;

  private readonly spawnFn: typeof nodeSpawn;
  private readonly clientFactory: (socketPath: string) => MpvClient;
  private readonly socketPathFactory: () => string;

  constructor(private readonly options: PlayerSupervisorOptions = {}) {
    this.incidents = new IncidentTracker("player", options.reporter);
    this.spawnFn = options.spawn ?? nodeSpawn;
    this.clientFactory =
      options.createClient ?? ((socketPath) => new MpvClient({ socketPath }));
    this.socketPathFactory = options.createSocketPath ?? (() => createMpvSocketPath());
  }

  // -------------------------------------------------------------------------
  // Status
  // -------------------------------------------------------------------------

  /** Where the binary is, or null. Recomputed each call so a fetch mid-session is noticed. */
  private locate() {
    return resolvePlayerBinary({
      packaged: this.options.packaged ?? false,
      resourcesPath: this.options.resourcesPath,
      repoRoot: this.options.repoRoot,
      platform: this.options.platform,
      arch: this.options.arch,
      env: this.options.env,
      exists: this.options.exists,
    });
  }

  getStatus(): PlayerStatus {
    const binary = this.locate();
    if (!binary) {
      return {
        available: false,
        running: false,
        reconnecting: false,
        restartAttempts: this.restartAttempts,
        error: playerUnavailableReason({
          packaged: this.options.packaged ?? false,
          platform: this.options.platform,
          arch: this.options.arch,
        }),
      };
    }
    return {
      available: true,
      running: this.child !== null && this.client !== null,
      reconnecting: this.reconnecting,
      restartAttempts: this.restartAttempts,
      error: this.gaveUpReason ?? undefined,
      source: binary.source,
    };
  }

  getSnapshot(): PlayerSnapshot {
    return {
      status: this.getStatus(),
      playback: { ...this.playback },
      audio: this.getAudioState(),
    };
  }

  /** Subscribe to state pushes. Returns an unsubscribe function. */
  onSnapshot(listener: SnapshotListener): () => void {
    this.snapshotListeners.add(listener);
    return () => this.snapshotListeners.delete(listener);
  }

  /** Subscribe to end-of-file, which PLAYER-04 advances the queue on. */
  onEndFile(listener: EndFileListener): () => void {
    this.endFileListeners.add(listener);
    return () => this.endFileListeners.delete(listener);
  }

  /**
   * Subscribe to mpv starting a playlist entry.
   *
   * How the queue learns that mpv advanced *by itself* into a preloaded entry,
   * which is what gapless playback looks like from out here (DEC-056).
   */
  onStartFile(listener: StartFileListener): () => void {
    this.startFileListeners.add(listener);
    return () => this.startFileListeners.delete(listener);
  }

  /**
   * Subscribe to mpv running out of things to play (PLAYER-10).
   *
   * `idle-active` going true is the only *definitive* statement mpv makes that
   * it has stopped and will not start anything else on its own. PLAYER-10 needs
   * it because a file that fails to load is normally walked past by mpv into
   * the preloaded entry — but when there is no preloaded entry, or the append
   * lost the race with the failure, mpv simply goes idle and playback would
   * stall silently in the middle of a queue.
   */
  onIdle(listener: IdleListener): () => void {
    this.idleListeners.add(listener);
    return () => this.idleListeners.delete(listener);
  }

  /**
   * Whether mpv is sitting with nothing to play, right now.
   *
   * The event above is an edge and this is the level, and both are needed:
   * `end-file` and `idle-active` are separate messages on the same socket and
   * arrive in either order. A listener that only watched the edge would miss
   * the case where mpv reported itself idle *before* the failure that explains
   * it — and an observed property only fires on change, so no second edge ever
   * comes to correct it.
   */
  get isIdle(): boolean {
    return this.idleActive;
  }

  /** The audio output as asked for and as it is (PLAYER-11, DEC-055). */
  getAudioState(): AudioState {
    return {
      device: this.audio.device,
      exclusive: this.audio.exclusive,
      activeDevice: this.activeAudio.device,
      activeExclusive: this.activeAudio.exclusive,
      exclusiveSupported: exclusiveOutputSupported(this.options.platform ?? process.platform),
    };
  }

  /**
   * The devices mpv can see right now (DEC-055).
   *
   * Asked for rather than cached: interfaces are plugged in and unplugged while
   * the app runs, and a picker showing last hour's list is a picker that offers
   * a device which is no longer there. Starts the player if it is not running,
   * because only mpv can answer.
   */
  async listAudioDevices(): Promise<AudioDevice[]> {
    await this.ensureRunning();
    const client = this.requireClient();
    const devices = await client.getAudioDeviceList();
    if (!Array.isArray(devices)) return [];
    return devices
      .filter(
        (device): device is AudioDevice =>
          typeof device?.name === "string" && device.name !== "",
      )
      .map((device) => ({
        name: device.name,
        description:
          typeof device.description === "string" && device.description !== ""
            ? device.description
            : device.name,
      }));
  }

  /**
   * Choose the output, or fall back to it.
   *
   * `applyNow` distinguishes the two callers. The user choosing a device is a
   * choice and is remembered; the controller falling back because the device
   * is gone is not, and must not overwrite what the user asked for — the
   * interface may be plugged in again in a minute.
   */
  async setAudioSettings(
    settings: Partial<AudioSettings>,
    options: { remember?: boolean } = {},
  ): Promise<void> {
    const remember = options.remember ?? true;
    const next: AudioSettings = {
      device: settings.device ?? this.activeAudio.device,
      exclusive: settings.exclusive ?? this.activeAudio.exclusive,
    };
    if (remember) this.audio = { ...next };
    this.activeAudio = { ...next };
    this.push(true);
    // Applied to a player that is not running would start one for nothing:
    // the settings are put back by `restoreAudio` when it next starts.
    if (!this.client) return;
    await this.applyAudio(this.client);
  }

  /**
   * The last few lines mpv wrote about itself.
   *
   * PLAYER-10 asks for a failure to be logged, and this is where the player's
   * own words about it are kept. The renderer never sees them: a user is told
   * "could not play that track", and the reason mpv gave for *why* belongs in
   * diagnostics rather than in a toast.
   */
  recentOutput(): readonly string[] {
    return [...this.output];
  }

  // -------------------------------------------------------------------------
  // Lifecycle
  // -------------------------------------------------------------------------

  /**
   * Start mpv if it is not already running.
   *
   * Concurrent callers share one attempt — two rapid double-clicks must not
   * race two processes onto two sockets.
   */
  async ensureRunning(): Promise<void> {
    if (this.disposed) throw new PlayerUnavailableError("The player has been shut down.");
    if (this.child && this.client) return;
    if (this.starting) return this.starting;

    this.starting = this.start().finally(() => {
      this.starting = null;
    });
    return this.starting;
  }

  private async start(): Promise<void> {
    const binary = this.locate();
    if (!binary) {
      throw new PlayerUnavailableError(
        playerUnavailableReason({
          packaged: this.options.packaged ?? false,
          platform: this.options.platform,
          arch: this.options.arch,
        }),
      );
    }

    this.unrecoverableExit = false;
    this.lastBinaryPath = binary.path;
    const socketPath = this.socketPathFactory();
    const args = buildMpvArgs(socketPath, this.options.mpvArgs ?? []);

    let child: ChildProcess;
    try {
      child = this.spawnFn(binary.path, args, {
        cwd: path.dirname(binary.path),
        stdio: ["ignore", "pipe", "pipe"],
        windowsHide: true,
      });
    } catch (error) {
      throw new PlayerUnavailableError(
        `Could not start the audio player at ${binary.path}: ${(error as Error).message}`,
      );
    }

    this.drainOutput(child);

    // A spawn that fails asynchronously (ENOENT) reports through `error`.
    let spawnError: Error | null = null;
    child.once("error", (error: Error) => {
      spawnError = error;
    });

    // When this process was spawned, for the uptime an incident reports. Its own, not the last
    // good start's (`startedAt`), which is stale for a process that dies while it is starting.
    const spawnedAt = Date.now();
    let exited = false;
    child.once("exit", (code: number | null, signal: NodeJS.Signals | null) => {
      exited = true;
      if (this.child !== child) return; // superseded by a restart
      this.stopHeartbeat();
      const stalled = this.stalledChild === child;
      if (stalled) this.stalledChild = null;
      const uptimeMs = Date.now() - spawnedAt;
      const ranFor = this.startedAt > 0 ? Date.now() - this.startedAt : 0;
      this.child = null;
      this.startedAt = 0;
      this.client?.close();
      this.client = null;
      this.clearStableTimer();
      this.markStopped();
      if (this.stopping || this.disposed) return;
      if (code !== null && UNRECOVERABLE_EXIT_CODES.has(code >>> 0)) this.unrecoverableExit = true;
      if (stalled && this.stallRepeat) {
        // Already reported this session: a step on the trail, not another event.
        try {
          this.options.reporter?.breadcrumb("process", "player stopped answering", { uptime_ms: uptimeMs });
        } catch {
          /* reporting must never stop a supervisor */
        }
      } else {
        // What it was: a process that stopped answering, killed by us, not one that crashed.
        this.incidents.exited({ code, signal: stalled ? "heartbeat" : signal, uptimeMs });
      }
      const stableFor = this.options.stableUptimeMs ?? PLAYER_STABLE_UPTIME_MS;
      if (ranFor >= stableFor && ranFor > 0) {
        // It ran properly for a while, so this is a new problem rather than a
        // continuation of a crash loop: give it a full budget again.
        this.restartAttempts = 0;
        this.gaveUpReason = null;
      }
      // A restart already running (`scheduleRestart`) sees this exit as a failed start and goes on
      // by itself; a second loop beside it is how one incident became several reports.
      if (this.reconnecting) return;
      // Not before stdout and stderr have been read to their end: the last words are what the report is for.
      void this.drained(child).then(() => {
        if (this.stopping || this.disposed || this.child !== null || this.reconnecting) return;
        void this.scheduleRestart();
      });
    });

    this.child = child;
    // A quit can land between the spawn and here: Playwright asks the app to quit through the
    // inspector, which runs it in the middle of whatever JavaScript is running. dispose() then
    // found no child to stop, and this mpv outlived the app, holding the e2e runner's pipes.
    if (this.disposed) {
      this.child = null;
      try {
        child.kill();
      } catch {
        /* already gone */
      }
      throw new PlayerUnavailableError("The player has been shut down.");
    }

    const client = this.clientFactory(socketPath);
    try {
      await this.connectWithRetry(client, () => spawnError, () => exited);
    } catch (error) {
      // Windows could not load mpv at all: the exit handler has already seen the code and ended the
      // restart loop, so the first thing the user reads is the clear message.
      const loaderFailure = this.unrecoverableExit;
      this.child = null;
      try {
        child.kill();
      } catch {
        /* already gone */
      }
      if (loaderFailure) throw new PlayerUnavailableError(PLAYER_MISSING_DLL_MESSAGE);
      throw new PlayerUnavailableError(
        `The audio player did not start: ${(error as Error).message}`,
      );
    }

    this.client = client;
    client.on("error", (error: Error) => {
      // The transport failed — almost always a pipe that closed under a write
      // because mpv exited. `close` follows and does the recovery; what this
      // adds is that the reason is *kept*, and that `MpvClient` has a listener
      // at all: without one, Node turns the emit into an uncaught exception.
      this.note(`[ipc] ${error.message}`);
    });
    client.on("close", () => {
      if (this.client !== client) return;
      this.client = null;
    });
    client.on("start-file", (info) => {
      for (const listener of this.startFileListeners) listener(info);
    });
    client.on("event", (event: { event?: string }) => {
      if (event.event !== "file-loaded") return;
      // mpv's `file-loaded` carries no playlist entry id (and mpvClient passes
      // it through raw), so it cannot be matched to an open the way `end-file`
      // is; it settles whatever is opening.
      this.settleOpening();
      void this.meterOnLoad(client);
      // mpv's `end-file` for the file this one replaced (or for the track that
      // ended into a gapless successor) cleared `playing`, and `pause` does not
      // change across a switch, so nothing else would set it again. The
      // `filePath` check keeps a late event after `stopPlayback()` from
      // reviving the state.
      this.playback = {
        ...this.playback,
        playing: !this.playback.paused && this.playback.filePath !== null,
      };
      this.push(true);
    });
    client.on("end-file", (info) => {
      // Only the end of the entry being opened settles its wait; the file it
      // replaced ends first and must not release a seek meant for the new one.
      // `undefined` = `loadFile` has not answered yet; `null` = mpv gave no id.
      const waitingFor = this.openingEntryId;
      if (
        waitingFor === null ||
        info.playlistEntryId === undefined ||
        (waitingFor !== undefined && info.playlistEntryId === waitingFor)
      ) {
        this.settleOpening();
      }
      this.seekTarget = null;
      this.releasePause();
      this.playback = { ...this.playback, playing: false };
      this.push(true);
      for (const listener of this.endFileListeners) listener(info);
    });

    await this.observeState(client);
    // The meter is not added here: at idle mpv accepts any `af add` and a filter FFmpeg rejects
    // then fails the first track. It is added on the first `file-loaded` (see `meterOnLoad`).
    this.levelsOk = false;
    await this.restoreAudio(client);
    // It died while it was being set up: a failed start, for whoever is starting it to see.
    if (exited) {
      client.close();
      this.client = null;
      throw new PlayerUnavailableError("The audio player exited while it was starting.");
    }
    this.startedAt = Date.now();
    this.gaveUpReason = null;
    this.startHeartbeat(child, client);
    this.push(true);
  }

  private stopHeartbeat(): void {
    this.heartbeat?.stop();
    this.heartbeat = null;
  }

  /**
   * While mpv is up, ask it `idle-active` over its IPC every 15 s (10 s to answer); three misses in
   * a row call it stopped (HARDEN-05, the engine's rule). Any answer counts, `true` or `false`.
   */
  private startHeartbeat(child: ChildProcess, client: MpvClient): void {
    this.stopHeartbeat();
    const beat = new Heartbeat({
      ...this.options.heartbeat,
      probe: async () => {
        // Its own request timeout, the heartbeat's: the client's default may be longer.
        await client.getProperty("idle-active", this.options.heartbeat?.timeoutMs ?? HEARTBEAT_TIMEOUT_MS);
        return true;
      },
      onDead: () => this.heartbeatLost(child),
    });
    this.heartbeat = beat;
    beat.start();
  }

  /** Three beats unanswered: treat it as an exit. Killing it is an exit the handler sees and restarts. */
  private heartbeatLost(child: ChildProcess): void {
    if (this.child !== child || this.stopping || this.disposed) return;
    this.heartbeat = null;
    this.stalledChild = child;
    this.stallRepeat = this.stallReported;
    this.stallReported = true;
    try {
      child.kill("SIGKILL");
    } catch {
      /* already gone */
    }
  }

  /**
   * Connect to mpv's socket, which does not exist the instant the process does.
   *
   * Retried rather than slept on: a fixed sleep is either too short on a loaded
   * machine or wasted time on a fast one.
   */
  private async connectWithRetry(
    client: MpvClient,
    spawnError: () => Error | null,
    gone: () => boolean,
  ): Promise<void> {
    const attempts = this.options.connectAttempts ?? PLAYER_CONNECT_ATTEMPTS;
    const retryMs = this.options.connectRetryMs ?? PLAYER_CONNECT_RETRY_MS;
    let lastError: Error | null = null;

    for (let attempt = 0; attempt < attempts; attempt += 1) {
      const failure = spawnError();
      if (failure) throw failure;
      // A process that has exited will never open its socket; do not wait out the attempts for it.
      if (gone()) throw new Error("the player exited before it could be connected to");
      try {
        await client.connect();
        return;
      } catch (error) {
        lastError = error as Error;
        await new Promise((resolve) => setTimeout(resolve, retryMs));
      }
    }
    throw lastError ?? new Error("could not connect to the player socket");
  }

  private async observeState(client: MpvClient): Promise<void> {
    for (const name of MPV_OBSERVED_PROPERTIES) {
      await client
        .observeProperty(name, (value) => this.applyProperty(name, value))
        .catch(() => {
          // A property this build does not know about must not stop playback;
          // the transport simply will not update that field.
        });
    }
  }

  /**
   * Add the loudness meter to this mpv, once, when its first file has loaded.
   *
   * Only while a file plays does a filter FFmpeg rejects come back as an error (mpv then reverts
   * the chain and playback goes on); at idle `af add` always "succeeds" and the bad graph would
   * fail the next track. Playback must never depend on the meter: every failure is swallowed and
   * the meter is reported as not available (`levelsAvailable`).
   */
  private async meterOnLoad(client: MpvClient): Promise<void> {
    if (this.meteredClients.has(client)) return;
    this.meteredClients.add(client);
    const failed: string[] = [];
    for (const filter of CROWD_METER_FILTERS) {
      try {
        await client.command(["af", "add", filter]);
        if (this.client !== client) return; // stopped or replaced meanwhile
        this.levelsOk = true;
        break;
      } catch (error) {
        failed.push(error instanceof Error ? error.message : String(error));
      }
    }
    if (!this.levelsOk) {
      this.note(`loudness meter unavailable: ${failed.join("; ")}`);
      return;
    }
    if (failed.length > 0) this.note(`loudness meter: first filter refused (${failed[0]}), second in use`);
    try {
      await client.observeProperty(`af-metadata/${CROWD_METER_LABEL}`, (value) => this.applyLevels(value));
    } catch (error) {
      this.levelsOk = false;
      this.note(`loudness meter not observable: ${error instanceof Error ? error.message : String(error)}`);
    }
  }

  /** Whether the loudness meter is running in the current mpv. */
  get levelsAvailable(): boolean {
    return this.levelsOk;
  }

  /** Listen for loudness readings (at most 30 a second); returns the unsubscribe. */
  onLevels(listener: (reading: PlayerLevels) => void): () => void {
    this.levelsListeners.add(listener);
    return () => {
      this.levelsListeners.delete(listener);
      if (this.levelsListeners.size === 0) this.clearLevelsTimer();
    };
  }

  private clearLevelsTimer(): void {
    if (this.levelsTimer) clearTimeout(this.levelsTimer);
    this.levelsTimer = null;
    this.pendingLevels = null;
  }

  private applyLevels(value: unknown): void {
    if (this.levelsListeners.size === 0) return;
    const map = value && typeof value === "object" ? (value as Record<string, unknown>) : {};
    this.pendingLevels = {
      rmsDb: parseDb(map["lavfi.astats.Overall.RMS_level"]),
      peakDb: parseDb(map["lavfi.astats.Overall.Peak_level"]),
    };
    if (this.levelsTimer) return; // the latest reading replaces the one waiting; nothing queues
    const wait = LEVELS_PUSH_INTERVAL_MS - (performance.now() - this.lastLevelsAt);
    if (wait <= 0) {
      this.flushLevels();
      return;
    }
    this.levelsTimer = setTimeout(() => {
      this.levelsTimer = null;
      this.flushLevels();
    }, wait);
    this.levelsTimer.unref?.();
  }

  private flushLevels(): void {
    const pending = this.pendingLevels;
    this.pendingLevels = null;
    if (!pending || this.levelsListeners.size === 0) return;
    this.lastLevelsAt = performance.now();
    const reading: PlayerLevels = { ...pending, position: this.playback.positionSeconds };
    for (const listener of this.levelsListeners) listener(reading);
  }

  /**
   * Put the volume and mute back after a start.
   *
   * A fresh mpv comes up at its own defaults. Without this, a restart after a
   * crash would silently undo whatever the user had set, and a volume set
   * before the first track ever played would be shown in the bar and not
   * actually be true.
   */
  private async restoreAudio(client: MpvClient): Promise<void> {
    if (this.playback.volume !== IDLE_PLAYBACK.volume) {
      await client.setVolume(this.playback.volume).catch(() => undefined);
    }
    if (this.playback.muted) await client.setMuted(true).catch(() => undefined);
    // A fresh player gets what the *user* asked for, not what a fallback
    // settled on: a restart is the natural moment to try the interface again.
    this.activeAudio = { ...this.audio };
    await this.applyAudio(client);
  }

  /**
   * Push the output settings into mpv.
   *
   * Never fatal. mpv takes a device name it has never heard of without
   * complaint (verified against the bundled build), and finds out at the next
   * `loadfile` — which is the failure the controller's fallback answers. A
   * throw here would instead take down whatever asked for the change.
   */
  private async applyAudio(client: MpvClient): Promise<void> {
    await client.setAudioDevice(this.activeAudio.device).catch(() => undefined);
    if (exclusiveOutputSupported(this.options.platform ?? process.platform)) {
      await client.setAudioExclusive(this.activeAudio.exclusive).catch(() => undefined);
    }
  }

  /**
   * Read mpv's stdout and stderr and keep the tail of both.
   *
   * The reading is not optional. The process is spawned with *pipes*, and a pipe nobody reads
   * fills up — at which point mpv blocks on its next write and the player stops responding,
   * taking playback with it. mpv logs to stdout with the terminal on and to stderr for some
   * things, and writes a line per file when they fail, so the case that fills 64 KB of pipe
   * buffer is precisely the one this step is about: a queue pointed at a drive that is not there.
   *
   * What is kept is bounded for the same reason: a tail, not a transcript. Both streams feed one
   * tail; each stream of each child has its own partial-line buffer.
   */
  private drainOutput(child: ChildProcess): void {
    this.drainStream(child.stdout);
    this.drainStream(child.stderr);
  }

  private drainStream(stream: ChildProcess["stdout"]): void {
    if (!stream) return;
    // Local to this stream of this child: an old child's unfinished line can never be glued to a
    // new child's first line, and the two streams never merge into one line.
    let partial = "";
    stream.setEncoding("utf-8");
    stream.on("data", (chunk: string) => {
      const text = partial + chunk;
      const lines = text.split(/\r?\n/);
      // A chunk can end mid-line; hold the remainder for the next one.
      partial = lines.pop() ?? "";
      for (const line of lines) this.note(line);
      // A line with no end is as long as a runaway write: keep it capped and start over.
      if (partial.length > 8192) {
        this.note(partial);
        partial = "";
      }
    });
    // What mpv wrote without a newline as it died is the last thing it said.
    stream.on("end", () => {
      this.note(partial);
      partial = "";
    });
    // A broken pipe on shutdown is not an error worth surfacing, but an
    // unhandled one on a stream would take the process down.
    stream.on("error", () => undefined);
  }

  /**
   * Resolves once everything the child wrote has been read (`close`), or after a second: a
   * grandchild holding the pipe open must not hold the restart up.
   */
  private drained(child: ChildProcess): Promise<void> {
    return new Promise<void>((resolve) => {
      const timer = setTimeout(resolve, 1000);
      timer.unref?.();
      child.once("close", () => {
        clearTimeout(timer);
        resolve();
      });
    });
  }

  /** Keep one line in the bounded diagnostics tail. */
  private note(line: string): void {
    if (line.trim() === "") return;
    this.output.push(capLine(line));
    if (this.output.length > PLAYER_OUTPUT_LINES) {
      this.output = this.output.slice(-PLAYER_OUTPUT_LINES);
    }
  }

  private applyProperty(name: string, value: unknown): void {
    let significant = false;
    let idle = false;
    switch (name) {
      case "time-pos": {
        if (this.pauseHold) {
          if (this.pauseSettling && typeof value === "number") this.pauseEvent?.(value);
          return;
        }
        const target = this.seekTarget;
        if (target) {
          // mpv reports null while a file opens, which is no arrival either.
          if (
            performance.now() < target.until &&
            (typeof value !== "number" || Math.abs(value - target.seconds) > SEEK_NEAR_S)
          ) {
            return;
          }
          this.seekTarget = null;
        }
        this.playback = {
          ...this.playback,
          positionSeconds: typeof value === "number" ? value : null,
        };
        break;
      }
      case "duration":
        this.playback = {
          ...this.playback,
          durationSeconds: typeof value === "number" ? value : null,
        };
        significant = true;
        break;
      case "pause": {
        const paused = value === true;
        const changed = paused !== this.playback.paused;
        significant = changed;
        this.playback = { ...this.playback, paused, playing: !paused && this.playback.filePath !== null };
        if (!paused) this.releasePause();
        else if (changed) void this.settlePause();
        break;
      }
      case "idle-active":
        this.idleActive = value === true;
        if (value === true) {
          this.playback = { ...this.playback, playing: false };
          significant = true;
          // After the state is settled, so a listener that reacts by playing
          // something sees an idle player rather than a half-updated one.
          idle = true;
        }
        break;
      default:
        break;
    }
    this.push(significant);
    if (idle) {
      for (const listener of this.idleListeners) listener();
    }
  }

  /** Let `time-pos` through again; a settle still in flight is dropped. */
  private releasePause(): void {
    this.pauseHold = false;
    if (this.pauseSettling) {
      this.pauseSettling = false;
      this.pauseToken += 1;
    }
  }

  /**
   * Read mpv's settled position once and push it as the paused position.
   *
   * The position the renderer last had is up to a push interval old, and the
   * `time-pos` that follows a pause is a few frames off it, so pushing either
   * would move a playhead that is meant to stop where the audio did.
   */
  private async settlePause(): Promise<void> {
    const token = (this.pauseToken += 1);
    this.pauseHold = true;
    this.pauseSettling = true;
    // A throttled push already waiting would carry the stale position.
    if (this.pushTimer) {
      clearTimeout(this.pushTimer);
      this.pushTimer = null;
    }
    const client = this.client;
    let timer: NodeJS.Timeout | undefined;
    let settled: number | null = null;
    try {
      // The first of mpv's answer, a `time-pos` it reports meanwhile, and the cap.
      const value = await Promise.race([
        Promise.resolve(client?.getProperty("time-pos") ?? null),
        new Promise<number>((resolve) => {
          this.pauseEvent = resolve;
        }),
        new Promise<null>((resolve) => {
          timer = setTimeout(() => resolve(null), SETTLE_READ_MS);
          timer.unref?.();
        }),
      ]);
      if (typeof value === "number" && Number.isFinite(value)) settled = value;
    } catch {
      // Keep the position it had.
    } finally {
      clearTimeout(timer);
      if (token === this.pauseToken) this.pauseEvent = null;
    }
    // Resumed, sought, or replaced meanwhile: that path pushes for itself.
    if (token !== this.pauseToken) return;
    this.pauseSettling = false;
    if (settled !== null && this.seekTarget === null) {
      this.playback = { ...this.playback, positionSeconds: settled };
    }
    this.push(true);
  }

  private markStopped(): void {
    this.releasePause();
    // The file is gone with the process: Play must load it again, not unpause nothing.
    this.playback = { ...this.playback, playing: false, filePath: null, positionSeconds: null };
    this.push(true);
  }

  /**
   * Which imported DLLs the player that Windows could not load cannot find, for the incident.
   * A bounded read of a few headers; it never throws and never decides anything, so a failure
   * is an empty answer and the give-up goes ahead exactly as it would have.
   */
  private async diagnoseMissingDlls(): Promise<MissingDlls> {
    const exe = this.lastBinaryPath;
    if (exe === null) return NO_MISSING_DLLS;
    try {
      await new Promise<void>((resolve) => setImmediate(resolve));
      const find = this.options.findMissingDlls ?? ((p: string) => findMissingDlls(p));
      const found = find(exe);
      return { missing: found.missing.slice(0, 16), missingDelay: found.missingDelay.slice(0, 16) };
    } catch {
      return NO_MISSING_DLLS;
    }
  }

  /**
   * Bring a crashed player back, up to a bounded number of attempts.
   *
   * Playback is not resumed: the queue lives in PLAYER-04 and, per DEC-014,
   * CuePoint does not restore a position. Coming back ready to play is the
   * goal, not pretending the crash did not happen.
   */
  private async scheduleRestart(): Promise<void> {
    const max = this.options.maxRestartAttempts ?? MAX_PLAYER_RESTART_ATTEMPTS;
    const backoff = this.options.restartBackoffMs ?? PLAYER_RESTART_BACKOFF_MS;

    if (this.unrecoverableExit || this.restartAttempts >= max) {
      // Before any state changes, and off this turn of the event loop: reading the executable's
      // headers is quick but synchronous, and the give-up must not wait on a slow disk's turn.
      const missing = this.unrecoverableExit ? await this.diagnoseMissingDlls() : NO_MISSING_DLLS;
      if (this.disposed) return;
      this.reconnecting = false;
      // A missing or unloadable DLL is the same on every start: say so, once, instead of looping.
      this.gaveUpReason = this.unrecoverableExit
        ? PLAYER_MISSING_DLL_MESSAGE
        : "The audio player stopped responding. Play a track to try again.";
      // The incident's one event (REPORT-05), with the words the user was told.
      this.incidents.gaveUp(
        this.gaveUpReason,
        { output: this.output },
        this.unrecoverableExit ? "missing-dll" : "gave-up",
        missing,
      );
      this.push(true);
      return;
    }

    const delay = backoff[this.restartAttempts] ?? backoff.at(-1) ?? 4000;
    this.restartAttempts += 1;
    this.reconnecting = true;
    this.incidents.restarting(this.restartAttempts, delay);
    this.push(true);

    await new Promise<void>((resolve) => {
      this.restartTimer = setTimeout(resolve, delay);
      this.restartTimer.unref?.();
    });
    this.restartTimer = null;
    if (this.stopping || this.disposed) {
      this.reconnecting = false;
      return;
    }

    try {
      await this.start();
      this.reconnecting = false;
      this.watchStable();
      // Deliberately *not* resetting the attempt counter here. Starting is not
      // the same as working; the counter is cleared when the process proves
      // itself by surviving (see the exit handler) or when the user plays
      // something, which is a fresh deliberate act.
      this.push(true);
    } catch {
      this.reconnecting = false;
      await this.scheduleRestart();
    }
  }

  /**
   * Close the open incident once this mpv has stayed up for `stableUptimeMs`.
   *
   * Not when it merely starts: mpv that launches cleanly and dies at once (no audio device) starts
   * successfully every time, and an event per start would be the flapping report one incident
   * exists to prevent. An exit before the timer fires clears it, and the incident goes on.
   */
  private watchStable(): void {
    if (!this.incidents.isOpen || this.child === null) return;
    const child = this.child;
    this.clearStableTimer();
    this.stableTimer = setTimeout(() => {
      this.stableTimer = null;
      if (this.child === child) this.incidents.recovered({ output: this.output });
    }, this.options.stableUptimeMs ?? PLAYER_STABLE_UPTIME_MS);
    this.stableTimer.unref?.();
  }

  private clearStableTimer(): void {
    if (this.stableTimer) clearTimeout(this.stableTimer);
    this.stableTimer = null;
  }

  /** Stop mpv: ask politely, then insist. */
  async stop(): Promise<void> {
    this.stopping = true;
    this.stopHeartbeat();
    this.clearStableTimer();
    if (this.restartTimer) {
      clearTimeout(this.restartTimer);
      this.restartTimer = null;
    }
    this.reconnecting = false;
    this.clearLevelsTimer();
    this.levelsOk = false;

    const child = this.child;
    const client = this.client;
    this.child = null;
    this.client = null;

    if (client) {
      // `quit` lets mpv release the audio device itself, which matters most in
      // exclusive mode (DEC-055) where a killed process can leave the device
      // held.
      await client.command(["quit"]).catch(() => undefined);
      client.close();
    }

    if (child && child.exitCode === null && child.signalCode === null) {
      await new Promise<void>((resolve) => {
        let settled = false;
        const finish = () => {
          if (settled) return;
          settled = true;
          resolve();
        };
        child.once("exit", finish);
        const timer = setTimeout(() => {
          try {
            child.kill("SIGKILL");
          } catch {
            /* already gone */
          }
          finish();
        }, PLAYER_QUIT_TIMEOUT_MS);
        timer.unref?.();
        try {
          child.kill();
        } catch {
          finish();
        }
      });
    }

    this.playback = { ...IDLE_PLAYBACK, volume: this.playback.volume, muted: this.playback.muted };
    this.stopping = false;
    this.push(true);
  }

  /** Shut down for good. Called on app quit; the supervisor is unusable after. */
  async dispose(): Promise<void> {
    this.disposed = true;
    // Quitting with an incident open: it is dropped, unsent (see `processWatch.ts`).
    this.incidents.abandon();
    if (this.pushTimer) {
      clearTimeout(this.pushTimer);
      this.pushTimer = null;
    }
    await this.stop();
    this.snapshotListeners.clear();
    this.endFileListeners.clear();
    this.startFileListeners.clear();
    this.idleListeners.clear();
    this.levelsListeners.clear();
    this.clearLevelsTimer();
  }

  // -------------------------------------------------------------------------
  // Transport
  // -------------------------------------------------------------------------

  /**
   * Play one file.
   *
   * Starting the player and playing a file are different failures with
   * different messages — the risk PLAYER-03 was flagged for. A missing binary
   * throws `PlayerUnavailableError` here and now; a file that will not decode
   * arrives later as an `end-file` event, which is PLAYER-10's to report.
   */
  async play(
    filePath: string,
    /** Load at this position, paused or not, without ever sounding from 0:00 (a reacquire). */
    resume?: { seconds: number; paused: boolean },
  ): Promise<number | null> {
    await this.ensureRunning();
    const client = this.requireClient();
    this.restartAttempts = 0;
    this.seekTarget = null;
    this.releasePause();
    this.trackEpoch += 1;
    this.trackLoadedAt = Date.now();
    const pauseRequests = this.pauseRequests;
    this.playback = {
      ...this.playback,
      filePath,
      playing: !resume?.paused,
      paused: resume?.paused ?? false,
      positionSeconds: resume?.seconds ?? null,
      durationSeconds: null,
    };
    // Not idle any more, whatever mpv last said: it is about to play this or
    // fail it. Waiting for the property to catch up would leave a window in
    // which a failure looks like it arrived at an already-idle player.
    const wasIdle = this.idleActive;
    this.idleActive = false;
    this.push(true);
    this.settleOpening();
    const opening = new Promise<void>((resolve) => (this.opened = resolve));
    this.opening = opening;
    this.openingEntryId = undefined;
    // `replace` clears mpv's playlist, so any preloaded entry goes with it —
    // verified against the bundled build, where playlist-count returns to 1.
    let entryId: number | null;
    try {
      // Set for the whole player, not per file: mpv undoes a per-file pause when that file
      // ends, which would open the next gapless track paused.
      if (resume) await client.setPaused(resume.paused);
      entryId = await client.loadFile(filePath, "replace", resume && { seconds: resume.seconds });
    } catch (error) {
      // Nothing was loaded: say so, unless a newer open has taken over.
      if (this.opening === opening) {
        this.settleOpening();
        this.idleActive = wasIdle;
        this.playback = { ...this.playback, filePath: null, playing: false, positionSeconds: null };
        this.push(true);
      }
      throw error;
    }
    // Only if no newer open has started while the command was in flight: an
    // older answer must not stand in for the newer open's entry id.
    if (this.opening === opening && this.openingEntryId === undefined) {
      this.openingEntryId = entryId ?? null;
    }
    // A reacquire has already set the pause it wants, and a pause pressed while the file was
    // loading is newer than this play: undoing it would leave the track running.
    if (!resume && this.pauseRequests === pauseRequests) await client.setPaused(false);
    return entryId;
  }

  /**
   * Append a file to mpv's playlist so it can start without a gap.
   *
   * This is what DEC-056 actually requires: `--gapless-audio` only avoids a gap
   * *within* mpv's own playlist, so the next track has to be there before the
   * current one ends. Loading it on `end-file` instead would put a gap between
   * every pair of tracks, which is the thing the decision rules out.
   */
  async enqueue(filePath: string): Promise<number | null> {
    const client = this.requireClient();
    // `append`, deliberately not `append-play`. `append-play` starts playback
    // when mpv happens to be idle, which sounds like useful robustness and is
    // actually a way to start music nobody asked for: after a queue finishes,
    // mpv is idle, and any later queue edit would preload — and therefore
    // begin playing — the first track. Preloading is for continuing playback
    // that is already happening; the controller decides when to *start*.
    return client.loadFile(filePath, "append");
  }

  /**
   * Take a preloaded entry back out of mpv's playlist, because what comes next has changed.
   * An entry mpv has already started is left alone. Never throws: a stale entry that stays
   * is still caught by the controller when mpv reaches it.
   */
  async removePreloaded(entryId: number): Promise<boolean> {
    if (this.client === null) return false;
    try {
      return await this.client.removePlaylistEntry(entryId);
    } catch {
      return false;
    }
  }

  /** True when mpv is up and can take playlist commands. */
  get isRunning(): boolean {
    return this.child !== null && this.client !== null;
  }

  /** The file currently loaded, for the controller's bookkeeping. */
  get currentFilePath(): string | null {
    return this.playback.filePath;
  }

  async pause(): Promise<void> {
    await this.setPaused(true);
  }

  async resume(): Promise<void> {
    await this.setPaused(false);
  }

  async togglePause(): Promise<void> {
    await this.setPaused(!this.playback.paused);
  }

  private async setPaused(paused: boolean): Promise<void> {
    const client = this.requireClient();
    this.pauseRequests += 1;
    await this.setPauseAnswered(client, paused);
    this.playback = { ...this.playback, paused, playing: !paused && this.playback.filePath !== null };
    if (paused) {
      await this.settlePause();
      return;
    }
    this.releasePause();
    this.push(true);
  }

  /**
   * Set mpv's pause, waiting longer once if it is slow to answer (ELECTRON-M: on one Windows PC
   * mpv took over 5 s to answer a Pause 11 s into a track, then carried on). Setting pause twice
   * is harmless and a late answer to the first ask is ignored. A second silence fails the button,
   * carrying mpv's last lines and the timing for the report, since only those can say why.
   */
  private async setPauseAnswered(client: MpvClient, paused: boolean): Promise<void> {
    try {
      await client.setPaused(paused);
      return;
    } catch (error) {
      if (!(error instanceof MpvTimeoutError)) throw error;
    }
    try {
      await client.setPaused(paused, PAUSE_RETRY_TIMEOUT_MS);
    } catch (error) {
      if (error instanceof MpvTimeoutError) {
        const now = Date.now();
        error.reportExtra = {
          pause_requested: paused,
          since_track_loaded_ms: this.trackLoadedAt > 0 ? now - this.trackLoadedAt : null,
          player_uptime_ms: this.startedAt > 0 ? now - this.startedAt : null,
          player_output: this.output.slice(-PAUSE_REPORT_OUTPUT_LINES),
        };
      }
      throw error;
    }
  }

  async seek(seconds: number): Promise<void> {
    const client = this.requireClient();
    // Before the command, so the drawing moves at once and every push carries the target.
    const target = { seconds, until: Number.POSITIVE_INFINITY };
    const before = this.playback.positionSeconds;
    const epoch = this.trackEpoch;
    this.releasePause();
    this.seekTarget = target;
    this.playback = { ...this.playback, positionSeconds: seconds };
    this.push(true);
    try {
      await client.seek(seconds, "absolute");
    } catch (error) {
      // mpv refuses a seek while the file it was just given is still opening:
      // seek once it has, or give up after OPENING_WAIT_MS, as a stalled open
      // ends in an `end-file` that settles the wait anyway.
      const opening = this.opening;
      try {
        if (!opening) throw error;
        await Promise.race([opening, new Promise((resolve) => setTimeout(resolve, OPENING_WAIT_MS))]);
        // Another track was played or playback stopped meanwhile: this seek is not meant for it.
        if (this.trackEpoch !== epoch) return;
        await this.requireClient().seek(seconds, "absolute");
      } catch (failure) {
        if (this.seekTarget === target) {
          // mpv never reached the target: show where it still is.
          this.seekTarget = null;
          this.playback = { ...this.playback, positionSeconds: before };
          this.push(true);
        }
        throw failure;
      }
    }
    // A newer seek or a stop has replaced or cleared the target; leave that alone.
    if (this.seekTarget === target) target.until = performance.now() + SEEK_SETTLE_MS;
    this.push(true);
  }

  async setVolume(volume: number): Promise<void> {
    const clamped = Math.max(0, Math.min(100, volume));
    this.playback = { ...this.playback, volume: clamped };
    this.push(true);
    if (this.client) await this.client.setVolume(clamped);
  }

  async setMuted(muted: boolean): Promise<void> {
    this.playback = { ...this.playback, muted };
    this.push(true);
    if (this.client) await this.client.setMuted(muted);
  }

  private settleOpening(): void {
    this.opened?.();
    this.opened = null;
    this.opening = null;
    this.openingEntryId = null;
  }

  /** Stop playback without shutting the process down. */
  async stopPlayback(): Promise<void> {
    this.settleOpening();
    this.seekTarget = null;
    this.releasePause();
    this.trackEpoch += 1;
    this.trackLoadedAt = 0;
    const client = this.client;
    this.playback = { ...IDLE_PLAYBACK, volume: this.playback.volume, muted: this.playback.muted };
    this.push(true);
    if (client) await client.stop().catch(() => undefined);
  }

  private requireClient(): MpvClient {
    if (!this.client) {
      throw new PlayerUnavailableError("The audio player is not running.");
    }
    return this.client;
  }

  // -------------------------------------------------------------------------
  // Pushing state
  // -------------------------------------------------------------------------

  /**
   * Publish a snapshot, coalescing position-only updates.
   *
   * `significant` means something a person would notice — paused, a new track,
   * the sidecar's health — and goes out immediately. Position alone is
   * throttled, because otherwise the renderer re-renders continuously for the
   * length of every track.
   */
  private push(significant: boolean): void {
    if (this.snapshotListeners.size === 0) return;
    // A pause is reading its settled position: its own push carries everything.
    if (this.pauseSettling) return;
    const interval = this.options.positionPushIntervalMs ?? POSITION_PUSH_INTERVAL_MS;
    const now = performance.now();

    if (significant || now - this.lastPushAt >= interval) {
      if (this.pushTimer) {
        clearTimeout(this.pushTimer);
        this.pushTimer = null;
      }
      this.lastPushAt = now;
      const snapshot = this.getSnapshot();
      for (const listener of this.snapshotListeners) listener(snapshot);
      return;
    }

    if (this.pushTimer) return;
    this.pushTimer = setTimeout(() => {
      this.pushTimer = null;
      if (this.pauseSettling) return;
      this.lastPushAt = performance.now();
      const snapshot = this.getSnapshot();
      for (const listener of this.snapshotListeners) listener(snapshot);
    }, interval - (now - this.lastPushAt));
    this.pushTimer.unref?.();
  }
}
