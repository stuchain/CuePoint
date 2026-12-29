import { EventEmitter } from "node:events";
import net from "node:net";
import os from "node:os";
import path from "node:path";

import { isLocalFilePath } from "./localFilePath";
import { osPath } from "./longPath";

/**
 * The mpv JSON IPC protocol, and nothing else (PLAYER-02, DEC-049).
 *
 * This module speaks to an mpv process over a socket. It does not start one,
 * does not know what a track is, and has no opinion about what should play
 * next — PLAYER-03 owns the process lifecycle and PLAYER-04 owns the queue.
 * Keeping it at protocol level is what makes it testable against a plain
 * `net.createServer`, with no mpv binary anywhere near the test suite.
 *
 * ## The protocol
 *
 * Newline-delimited JSON in both directions. A command is
 * `{"command": [...], "request_id": N}`; its reply is
 * `{"error": "success", "data": ..., "request_id": N}`. Anything carrying an
 * `event` field and no `request_id` is an asynchronous event.
 *
 * Three things make that harder than it sounds, and each has a test:
 *
 * 1. **TCP is a stream, not a message queue.** A single `data` chunk can hold
 *    half a line, three lines, or a line split mid-multibyte-character. The
 *    buffering below exists for that, and is where a naive implementation
 *    breaks first — usually in production, under load, not in a demo.
 * 2. **Replies can arrive for requests we no longer care about** (a timed-out
 *    request, or a stale id after a reconnect). An unknown `request_id` is
 *    ignored, never treated as an error.
 * 3. **A closing socket must not leave promises pending forever.** Every
 *    in-flight request is rejected exactly once when the connection ends.
 */

/** Why mpv stopped playing a file. `end-file`'s `reason` field. */
type EndFileReason = "eof" | "stop" | "quit" | "error" | "redirect" | "unknown";

export interface MpvEndFile {
  reason: EndFileReason;
  /**
   * Why the file failed, when `reason` is `error` — e.g. "loading failed".
   *
   * mpv puts this in `file_error`, not `error`. Verified against the bundled
   * build, which emits
   * `{"event":"end-file","reason":"error","playlist_entry_id":1,"file_error":"loading failed"}`.
   * This is the text DEC-054's "skipped, and here is why" toast is built from,
   * so reading the wrong field loses the only explanation the user gets.
   */
  error?: string;
  playlistEntryId?: number;
}

/**
 * mpv began playing a playlist entry.
 *
 * The definitive signal that mpv advanced on its own — which is how gapless
 * works (DEC-056): the next file is appended before the current one ends, and
 * mpv moves to it without a gap. `playlist_entry_id` is stable per entry,
 * unlike `playlist-pos`, which shifts whenever the playlist is edited.
 */
export interface MpvStartFile {
  playlistEntryId: number | null;
}

interface MpvPropertyChange<T = unknown> {
  name: string;
  data: T;
  /** The observe id mpv echoes back, used to route to the right observer. */
  id: number;
}

/** Any event mpv pushes, in its raw shape. */
interface MpvEvent {
  event: string;
  [key: string]: unknown;
}

interface MpvClientOptions {
  /** Pipe (Windows) or unix socket path to connect to. */
  socketPath: string;
  /**
   * How long a single command may wait for its reply.
   *
   * Not optional in spirit: without it a wedged mpv leaves the UI waiting on a
   * promise that never settles, which is indistinguishable to a user from the
   * app hanging.
   */
  requestTimeoutMs?: number;
  /** How long `connect()` waits before giving up. */
  connectTimeoutMs?: number;
  /** Injected for tests; defaults to `net.connect`. */
  createConnection?: (socketPath: string) => net.Socket;
}

const DEFAULT_REQUEST_TIMEOUT_MS = 5_000;
const DEFAULT_CONNECT_TIMEOUT_MS = 10_000;

/**
 * The resampler, configured rather than assumed (PLAYER-11, DEC-055, DEC-005).
 *
 * These matter only in shared mode, and that is exactly when they matter: the
 * OS mixer runs at a fixed rate, so a 44.1 kHz track played on a 48 kHz mixer
 * is resampled on every single sample. Exclusive output avoids the conversion
 * altogether, which is the point of offering it.
 *
 * - `filter-size=32` is libswresample's maximum, twice the default 16. A longer
 *   sinc means better stopband rejection — less of the aliasing that a short
 *   filter folds back into the audible band.
 * - `phase-shift=12` gives a 4,096-entry phase table instead of 1,024, so the
 *   interpolation between filter phases contributes less error.
 *
 * **Not SoX.** DEC-005's reasoning names SoX resampling, and the bundled build
 * cannot do it: `--audio-swresample-o=resampler=soxr` on the pinned mpv gives
 * "SWR: Requested resampling engine is unavailable" followed by "libswresample
 * failed to initialize", and every track that needs resampling then fails to
 * play. Its FFmpeg is not built with libsoxr. Setting it would not be a quality
 * improvement, it would be silence — so the highest-quality settings the build
 * actually has are set instead, and `mpvAudio.integration.test.ts` fails if a
 * future build changes that in either direction.
 */
export const MPV_RESAMPLER_ARGS: readonly string[] = [
  "--audio-resample-filter-size=32",
  "--audio-resample-phase-shift=12",
];

/**
 * What every CuePoint mpv is started with (consumed by PLAYER-03's supervisor).
 *
 * Declared here, beside the protocol they enable, so the flags the client depends on cannot drift
 * away from it:
 *
 * - `--idle=yes` keeps mpv alive with an empty playlist, which is the whole premise of driving it
 *   over IPC rather than per-file.
 * - `--no-video`: this is an audio sidecar.
 * - `--no-config` makes playback deterministic. A user's `~/.config/mpv` could otherwise change
 *   decoding, output or key bindings underneath CuePoint, and the resulting bug reports would be
 *   unreproducible.
 * - `--gapless-audio=yes` is DEC-056: gapless is the promise, crossfade is explicitly not. No
 *   crossfade filter is configured, here or anywhere.
 * - `--audio-client-name` is what the OS mixer shows the user.
 * - `--terminal=yes --input-terminal=no`: the sidecar has no console input, but its warnings and
 *   errors are kept. `--no-terminal` silenced all output, so `player-output.txt` was always empty.
 *   With the terminal on, mpv logs to stdout (not stderr); the supervisor drains both. Console
 *   controls stay off, so SIGTERM/SIGINT keep their default action.
 * - `--msg-level=all=warn --msg-color=no`: only warnings and worse, as plain text, so the status
 *   line and "Playing: <path>" never reach the report.
 * - `--input-default-bindings=no --input-media-keys=no`: CuePoint owns media keys (`mediaKeys.ts`).
 *   mpv's built-in bindings map STOP and POWER to `quit`, and on macOS it registers with Now
 *   Playing, so Stop from Control Center, headphones or a remote could quit the player from
 *   outside with exit code 0 (Sentry ELECTRON-7).
 * - `--media-controls=no` (Windows only, `WINDOWS_MPV_ARGS`): mpv's SMTC integration drives mpv
 *   directly with stop, pause and next, and the flags above do not block it.
 */
export const MPV_BASE_ARGS: readonly string[] = [
  "--idle=yes",
  "--no-video",
  "--terminal=yes",
  "--input-terminal=no",
  "--msg-level=all=warn",
  "--msg-color=no",
  "--input-default-bindings=no",
  "--input-media-keys=no",
  "--no-config",
  // The sidecar plays files on this computer and nothing else: no YouTube helper (yt-dlp, if
  // installed) and no scripts, as the analysis decode does (K4).
  "--ytdl=no",
  "--load-scripts=no",
  "--gapless-audio=yes",
  "--audio-client-name=CuePoint",
  ...MPV_RESAMPLER_ARGS,
];

/**
 * The loudness meter, as an mpv audio filter (`af`) with the label `crowd`.
 *
 * `astats` only measures: the sound passes through byte for byte, and with `metadata=1` it
 * publishes its readings on the property `af-metadata/crowd`. It is deliberately not in
 * `MPV_BASE_ARGS`: a filter mpv cannot build at launch would stop the player starting, and the
 * user would lose their audio over a meter. The supervisor adds it with the `af add` command
 * once a file is playing. At idle mpv's `af add` only stores the option and always answers
 * success; the filter graph is built at the next `loadfile`, and a graph FFmpeg rejects fails
 * that file and every later one. While a file plays, a bad `af add` returns an error and mpv
 * reverts the chain, which is the only moment a failure is safe to try out.
 *
 * Two candidates, tried in order: older FFmpeg builds do not know the `measure_*` options (they
 * arrived together with `measure_overall`), and without them `astats` reports the overall
 * figures anyway, with more keys.
 */
export const CROWD_METER_LABEL = "crowd";
export const CROWD_METER_FILTERS: readonly string[] = [
  `@${CROWD_METER_LABEL}:lavfi=[astats=metadata=1:reset=1:measure_perchannel=none:measure_overall=RMS_level+Peak_level]`,
  `@${CROWD_METER_LABEL}:lavfi=[astats=metadata=1:reset=1]`,
];

/**
 * Windows only: `--media-controls` arrived in mpv 0.40, and Linux runs a distribution mpv (Ubuntu
 * 24.04 ships 0.37), which refuses an unknown option and exits before it opens its socket.
 */
export const WINDOWS_MPV_ARGS: readonly string[] = ["--media-controls=no"];

/** The full argument list for an mpv listening on `socketPath`. */
export function buildMpvArgs(
  socketPath: string,
  extra: readonly string[] = [],
  platform: NodeJS.Platform = process.platform,
): string[] {
  const platformArgs = platform === "win32" ? WINDOWS_MPV_ARGS : [];
  return [...MPV_BASE_ARGS, ...platformArgs, `--input-ipc-server=${socketPath}`, ...extra];
}

/**
 * The properties playback state is derived from (PLAYER-03/PLAYER-04).
 *
 * One list, so the supervisor cannot observe a property the client never
 * mirrors, or forget one and leave a transport control permanently stale:
 *
 * - `time-pos` / `duration` drive the position bar (DEC-052)
 * - `pause` keeps the play/pause button honest when mpv changes state itself
 * - `eof-reached` and `idle-active` are how "the track ended" and "the queue
 *   ran out" are told apart, which PLAYER-04's advance rules need
 */
export const MPV_OBSERVED_PROPERTIES: readonly string[] = [
  "time-pos",
  "duration",
  "pause",
  "eof-reached",
  "idle-active",
];

/** Distinguishes paths created within the same millisecond. */
let socketSequence = 0;

/**
 * A socket path unique to this process and instance.
 *
 * Never a fixed name: two CuePoint windows, or a stale pipe left by a crash,
 * would otherwise collide and one instance would drive the other's player.
 *
 * The sequence number is not decoration. `pid` + milliseconds looks unique
 * until two clients are constructed in the same tick — which is exactly what a
 * supervisor restarting a dead player does — and then two "unique" paths are
 * the same string.
 */
export function createMpvSocketPath(
  id: string = `${process.pid}-${Date.now().toString(36)}-${(socketSequence++).toString(36)}`,
): string {
  if (process.platform === "win32") {
    return `\\\\.\\pipe\\cuepoint-mpv-${id}`;
  }
  return path.join(os.tmpdir(), `cuepoint-mpv-${id}.sock`);
}

/** A command mpv answered with an error. */
export class MpvCommandError extends Error {
  constructor(
    readonly mpvError: string,
    readonly command: readonly unknown[],
  ) {
    super(`mpv rejected ${JSON.stringify(command)}: ${mpvError}`);
    this.name = "MpvCommandError";
  }
}

/** A command that never got a reply. */
export class MpvTimeoutError extends Error {
  /** What the caller knew when it gave up, for the report (ELECTRON-M); `reporting.ts` sends it as extras. */
  reportExtra?: Record<string, unknown>;

  constructor(
    readonly command: readonly unknown[],
    readonly timeoutMs: number,
  ) {
    super(`mpv did not answer ${JSON.stringify(command)} within ${timeoutMs}ms`);
    this.name = "MpvTimeoutError";
  }
}

/** The connection went away with commands still in flight. */
export class MpvConnectionError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "MpvConnectionError";
  }
}

interface PendingRequest {
  resolve: (value: unknown) => void;
  reject: (error: Error) => void;
  command: readonly unknown[];
  timer: NodeJS.Timeout;
}

type PropertyHandler = (value: unknown) => void;

/**
 * Events emitted by {@link MpvClient}.
 *
 * `error` is deliberately *not* a fatal signal here: a malformed line from mpv
 * is a protocol complaint, not a reason to tear down playback. Fatal ends of
 * the connection arrive as `close`.
 */
interface MpvClientEventMap {
  event: [MpvEvent];
  "property-change": [MpvPropertyChange];
  "start-file": [MpvStartFile];
  "end-file": [MpvEndFile];
  close: [Error | undefined];
  error: [Error];
}

/** Closer than this to the end of the current track, a queued entry is left for the start event. */
const PLAYLIST_REMOVE_MIN_REMAINING_SECONDS = 1;

export class MpvClient extends EventEmitter<MpvClientEventMap> {
  private socket: net.Socket | null = null;
  private buffer = "";
  private nextRequestId = 1;
  /** False once mpv has shown it takes `loadfile` options without an index (before 0.38). */
  private loadfileTakesIndex = true;
  private nextObserveId = 1;
  private readonly pending = new Map<number, PendingRequest>();
  private readonly observers = new Map<number, { name: string; handler: PropertyHandler }>();
  private closed = false;
  private connectPromise: Promise<void> | null = null;

  private readonly requestTimeoutMs: number;
  private readonly connectTimeoutMs: number;
  private readonly connectionFactory: (socketPath: string) => net.Socket;

  constructor(private readonly options: MpvClientOptions) {
    super();
    this.requestTimeoutMs = options.requestTimeoutMs ?? DEFAULT_REQUEST_TIMEOUT_MS;
    this.connectTimeoutMs = options.connectTimeoutMs ?? DEFAULT_CONNECT_TIMEOUT_MS;
    this.connectionFactory = options.createConnection ?? ((p) => net.connect(p));
  }

  get socketPath(): string {
    return this.options.socketPath;
  }

  get isConnected(): boolean {
    return this.socket !== null && !this.closed;
  }

  /** Number of commands awaiting a reply. Exposed for tests and diagnostics. */
  get pendingCount(): number {
    return this.pending.size;
  }

  /**
   * Open the connection. Idempotent: concurrent callers share one attempt,
   * which matters because PLAYER-03 may retry while a connect is in flight.
   */
  connect(): Promise<void> {
    if (this.connectPromise) return this.connectPromise;
    if (this.closed) {
      return Promise.reject(new MpvConnectionError("client is closed"));
    }

    this.connectPromise = new Promise<void>((resolve, reject) => {
      let settled = false;
      const socket = this.connectionFactory(this.options.socketPath);
      socket.setEncoding("utf8");

      const timer = setTimeout(() => {
        if (settled) return;
        settled = true;
        socket.destroy();
        this.connectPromise = null;
        reject(
          new MpvConnectionError(
            `timed out connecting to ${this.options.socketPath} after ${this.connectTimeoutMs}ms`,
          ),
        );
      }, this.connectTimeoutMs);
      // Never hold the process open just to wait for a connection.
      timer.unref?.();

      const onConnect = () => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        this.socket = socket;
        resolve();
      };

      const onError = (error: Error) => {
        if (settled) {
          // Post-connection errors end the connection; `close` follows.
          if (this.socket === socket) this.report(error);
          return;
        }
        settled = true;
        clearTimeout(timer);
        this.connectPromise = null;
        reject(error);
      };

      socket.on("connect", onConnect);
      socket.on("ready", onConnect);
      socket.on("error", onError);
      socket.on("data", (chunk: string | Buffer) => this.onData(chunk));
      socket.on("close", () => this.onClose(socket));
    });

    return this.connectPromise;
  }

  /**
   * Report a transport problem without turning it into a crash.
   *
   * `EventEmitter` **throws** when `error` is emitted and nothing is listening.
   * That is Node's oldest footgun, and in Electron's main process it is not a
   * log line — it is a modal "A JavaScript error occurred in the main process"
   * and an app that has to be restarted.
   *
   * The errors that reach here are the ordinary end of a socket's life: mpv
   * exits, the pipe goes with it, and the next write fails with `EPIPE`. That
   * is not a crash, it is a player that stopped — `close` follows immediately,
   * fails everything in flight and lets the supervisor restart it. Nothing is
   * swallowed: the supervisor listens and keeps the message with mpv's own
   * output for diagnostics.
   */
  private report(error: Error): void {
    if (this.listenerCount("error") === 0) return;
    this.emit("error", error);
  }

  /**
   * Close the connection and fail everything still in flight.
   *
   * Does not ask mpv to quit — that is process lifecycle, and PLAYER-03's.
   */
  close(): void {
    if (this.closed) return;
    this.closed = true;
    const socket = this.socket;
    this.socket = null;
    this.connectPromise = null;
    socket?.destroy();
    this.failPending(new MpvConnectionError("connection closed"));
  }

  /**
   * Send a raw command and resolve with its `data`.
   *
   * Everything else in this class is a wrapper around this.
   */
  command<T = unknown>(command: readonly unknown[], timeoutMs?: number): Promise<T> {
    if (this.closed) {
      return Promise.reject(new MpvConnectionError("client is closed"));
    }
    const socket = this.socket;
    if (!socket) {
      return Promise.reject(new MpvConnectionError("not connected"));
    }

    const requestId = this.nextRequestId++;
    const payload = `${JSON.stringify({ command, request_id: requestId })}\n`;

    return new Promise<T>((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(requestId);
        reject(new MpvTimeoutError(command, timeoutMs ?? this.requestTimeoutMs));
      }, timeoutMs ?? this.requestTimeoutMs);
      timer.unref?.();

      this.pending.set(requestId, {
        resolve: resolve as (value: unknown) => void,
        reject,
        command,
        timer,
      });

      socket.write(payload, (error) => {
        if (!error) return;
        // The write failed, so no reply is coming: settle now rather than
        // waiting out the timeout.
        const entry = this.pending.get(requestId);
        if (!entry) return;
        this.pending.delete(requestId);
        clearTimeout(entry.timer);
        reject(error);
      });
    });
  }

  async getProperty<T = unknown>(name: string, timeoutMs?: number): Promise<T> {
    return this.command<T>(["get_property", name], timeoutMs);
  }

  async setProperty(name: string, value: unknown, timeoutMs?: number): Promise<void> {
    await this.command(["set_property", name, value], timeoutMs);
  }

  /**
   * Watch a property, resolving to an unsubscribe function.
   *
   * The observe id is managed here so callers never see mpv's numbering; two
   * observers of the same property get their own ids and unsubscribe
   * independently.
   */
  async observeProperty(name: string, handler: PropertyHandler): Promise<() => Promise<void>> {
    const id = this.nextObserveId++;
    this.observers.set(id, { name, handler });
    try {
      await this.command(["observe_property", id, name]);
    } catch (error) {
      this.observers.delete(id);
      throw error;
    }
    let removed = false;
    return async () => {
      if (removed) return;
      removed = true;
      this.observers.delete(id);
      // Best effort: if the connection is already gone there is nothing to
      // unobserve, and failing here would be noise.
      if (this.isConnected) {
        await this.command(["unobserve_property", id]).catch(() => undefined);
      }
    };
  }

  /**
   * Typed wrappers for the properties Phase 5 actually drives.
   *
   * Thin on purpose, but not pointless: they keep mpv's property names in one
   * file. Spelled inline at each call site, a typo becomes a runtime
   * "property not found" in PLAYER-03 or PLAYER-06 instead of a compile error
   * here.
   */
  async setPaused(paused: boolean, timeoutMs?: number): Promise<void> {
    await this.setProperty("pause", paused, timeoutMs);
  }

  /** mpv's volume is 0-100, not 0-1. */
  async setVolume(volume: number): Promise<void> {
    await this.setProperty("volume", volume);
  }

  async setMuted(muted: boolean): Promise<void> {
    await this.setProperty("mute", muted);
  }

  /** DEC-055's device picker writes through here. */
  async setAudioDevice(device: string): Promise<void> {
    await this.setProperty("audio-device", device);
  }

  /**
   * WASAPI exclusive on Windows, hog mode on macOS (DEC-055).
   *
   * mpv accepts this while idle and applies it the next time it opens the audio
   * output, so there is no need to restart the player to change it.
   */
  async setAudioExclusive(exclusive: boolean): Promise<void> {
    await this.setProperty("audio-exclusive", exclusive);
  }

  async setSpeed(speed: number): Promise<void> {
    await this.setProperty("speed", speed);
  }

  /** The devices mpv can see, for DEC-055's picker. */
  async getAudioDeviceList(): Promise<Array<{ name: string; description: string }>> {
    return this.getProperty("audio-device-list");
  }

  /**
   * Load a file, resolving with mpv's id for the playlist entry it created.
   *
   * The id is what makes gapless advance trackable: appending the next file
   * returns an id, and the `start-file` event that fires when mpv reaches it
   * carries the same one. Positions cannot be used for this — they shift as
   * the playlist is edited.
   */
  async loadFile(
    file: string,
    mode: "replace" | "append" | "append-play" = "replace",
    /** Where to start, as a per-file option. Never `pause`: mpv restores it when the file ends. */
    start?: { seconds: number },
  ): Promise<number | null> {
    // An empty path is let through: mpv fails it at once, which is how an item with no file is
    // reported. Any other location must be a local file, never an address (K4).
    if (file !== "" && !isLocalFilePath(file)) {
      throw new Error("The location is not a file on this computer");
    }
    // A path past Windows' 259 characters is opened through the long-path prefix (HARDEN-06).
    const base = ["loadfile", osPath(file), mode];
    const load = (...rest: unknown[]) =>
      this.command<{ playlist_entry_id?: number } | null>([...base, ...rest]);
    let result: { playlist_entry_id?: number } | null;
    if (!start) {
      result = await load();
    } else {
      const options = `start=${start.seconds}`;
      // mpv 0.38 added an index argument before the options; 0.37 (Ubuntu 24.04) rejects it.
      if (this.loadfileTakesIndex) {
        try {
          result = await load(-1, options);
        } catch (error) {
          if (!(error instanceof MpvCommandError) || error.mpvError !== "invalid parameter") throw error;
          result = await load(options);
          this.loadfileTakesIndex = false;
        }
      } else {
        result = await load(options);
      }
    }
    const id = result?.playlist_entry_id;
    return typeof id === "number" ? id : null;
  }

  /**
   * Remove one entry from mpv's playlist by its entry id.
   *
   * `playlist-remove` wants an index and indexes shift as the playlist is edited, so the
   * id is mapped to its current index first. An entry mpv has already started (it is the
   * `current` one) is left alone: removing it would stop what is playing. Resolves true
   * when an entry was removed.
   */
  async removePlaylistEntry(entryId: number): Promise<boolean> {
    // At a track boundary mpv is about to start this entry itself, and an index read now may be
    // stale by the time `playlist-remove` lands. Leave it: `onStartFile` follows the queue then.
    // (The whole playlist is read, not just its last entry: the preload is usually last, but a
    // stale one whose removal failed earlier can sit behind a newer append.)
    const remaining = await this.getProperty<number | null>("time-remaining").catch(() => null);
    if (typeof remaining === "number" && remaining < PLAYLIST_REMOVE_MIN_REMAINING_SECONDS) return false;
    const playlist = await this.getProperty<Array<{ id?: number; current?: boolean; playing?: boolean }>>("playlist");
    const index = Array.isArray(playlist) ? playlist.findIndex((entry) => entry.id === entryId) : -1;
    const entry = index >= 0 ? playlist[index] : undefined;
    if (!entry || entry.current || entry.playing) return false;
    await this.command(["playlist-remove", index]);
    return true;
  }

  async stop(): Promise<void> {
    await this.command(["stop"]);
  }

  /** Seek. `absolute` is seconds from the start; `relative` is a delta. */
  async seek(seconds: number, mode: "absolute" | "relative" = "absolute"): Promise<void> {
    await this.command(["seek", seconds, mode]);
  }

  // -------------------------------------------------------------------------
  // Incoming data
  // -------------------------------------------------------------------------

  /**
   * Buffer and split newline-delimited JSON.
   *
   * The trailing partial line is kept for the next chunk. This is the part of
   * the protocol most likely to be got wrong, because it works fine right up
   * until a message is large enough or the machine busy enough to split.
   */
  private onData(chunk: string | Buffer): void {
    this.buffer += typeof chunk === "string" ? chunk : chunk.toString("utf8");

    let newlineIndex = this.buffer.indexOf("\n");
    while (newlineIndex !== -1) {
      const line = this.buffer.slice(0, newlineIndex).trim();
      this.buffer = this.buffer.slice(newlineIndex + 1);
      if (line) this.handleLine(line);
      newlineIndex = this.buffer.indexOf("\n");
    }
  }

  private handleLine(line: string): void {
    let message: Record<string, unknown>;
    try {
      message = JSON.parse(line) as Record<string, unknown>;
    } catch {
      // Not fatal. mpv is still running and the next line is probably fine;
      // tearing down playback over one unparseable line would be worse than
      // the line itself.
      this.report(new Error(`unparseable line from mpv: ${line.slice(0, 200)}`));
      return;
    }

    if (typeof message.request_id === "number") {
      this.handleResponse(message as { request_id: number; error?: string; data?: unknown });
      return;
    }
    if (typeof message.event === "string") {
      this.handleEvent(message as unknown as MpvEvent);
    }
    // Anything else is neither a reply nor an event: ignore it rather than
    // guess. mpv may add message shapes we do not know about.
  }

  private handleResponse(message: { request_id: number; error?: string; data?: unknown }): void {
    const entry = this.pending.get(message.request_id);
    if (!entry) {
      // A reply to a request that already timed out, or a stale id. Ignoring
      // it is the correct behaviour — the alternative is crashing on a
      // perfectly legal message.
      return;
    }
    this.pending.delete(message.request_id);
    clearTimeout(entry.timer);

    if (message.error && message.error !== "success") {
      entry.reject(new MpvCommandError(message.error, entry.command));
      return;
    }
    entry.resolve(message.data);
  }

  private handleEvent(event: MpvEvent): void {
    this.emit("event", event);

    if (event.event === "property-change") {
      const change: MpvPropertyChange = {
        name: String(event.name ?? ""),
        data: event.data,
        id: typeof event.id === "number" ? event.id : -1,
      };
      const observer = this.observers.get(change.id);
      observer?.handler(change.data);
      this.emit("property-change", change);
      return;
    }

    if (event.event === "start-file") {
      this.emit("start-file", {
        playlistEntryId:
          typeof event.playlist_entry_id === "number" ? event.playlist_entry_id : null,
      });
      return;
    }

    if (event.event === "end-file") {
      // `file_error` is what mpv actually sends; `error` is accepted as a
      // fallback so a future or older build that used the other spelling still
      // produces a message rather than silence.
      const fileError = event.file_error ?? event.error;
      this.emit("end-file", {
        reason: normalizeEndFileReason(event.reason),
        error: typeof fileError === "string" ? fileError : undefined,
        playlistEntryId:
          typeof event.playlist_entry_id === "number" ? event.playlist_entry_id : undefined,
      });
    }
  }

  /**
   * The socket ended.
   *
   * Only the *current* socket closing is fatal. A connection attempt that never
   * succeeded also emits `close`, and treating that as fatal made the client
   * single-use: `connect()` could be called once, and every retry afterwards
   * failed with "client is closed". Since mpv does not create its IPC socket
   * the instant its process exists, the supervisor always retries — so this
   * would have broken the first play of every session.
   *
   * Comparing identity also protects the other direction: a stale socket from
   * an abandoned attempt closing later must not tear down a connection that has
   * since succeeded.
   */
  private onClose(socket: net.Socket): void {
    if (this.socket !== socket) {
      // An attempt that never became the live connection. Nothing to tear down.
      return;
    }
    if (this.closed) return;
    this.closed = true;
    this.socket = null;
    this.connectPromise = null;
    const error = new MpvConnectionError("mpv connection closed");
    this.failPending(error);
    this.emit("close", error);
  }

  /** Reject every in-flight request exactly once. */
  private failPending(error: Error): void {
    const entries = [...this.pending.values()];
    this.pending.clear();
    for (const entry of entries) {
      clearTimeout(entry.timer);
      entry.reject(error);
    }
    this.observers.clear();
  }
}

function normalizeEndFileReason(value: unknown): EndFileReason {
  switch (value) {
    case "eof":
    case "stop":
    case "quit":
    case "error":
    case "redirect":
      return value;
    default:
      return "unknown";
  }
}
