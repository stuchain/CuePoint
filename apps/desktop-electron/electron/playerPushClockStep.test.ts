import { EventEmitter } from "node:events";
import { PassThrough } from "node:stream";
import { afterEach, describe, expect, it, vi } from "vitest";

import { PlayerSupervisor } from "./playerSupervisor";
import type { ProcessReporter } from "./processWatch";

/**
 * the player's push throttles measure elapsed time with the wall clock
 * (Date.now). When the wall clock steps BACKWARDS (NTP correction, manual change, VM resume,
 * dual-boot RTC fix), "time since the last push" is negative and the follow-up timer is armed for
 * interval + the size of the jump. While that timer is pending every later position/levels update
 * is dropped, so the playhead and the level meter freeze for as long as the clock jumped.
 *
 * Helpers copied from playerSupervisor.test.ts (not exported there).
 */

/** A child process that never existed. */
class FakeChild extends EventEmitter {
  exitCode: number | null = null;
  signalCode: NodeJS.Signals | null = null;
  killed = false;
  readonly killSignals: Array<string | undefined> = [];
  /**
   * A stderr pipe, because that is what the real spawn creates.
   *
   * `PassThrough` and not a bare emitter: the point of the supervisor reading
   * this is back-pressure, and only a real stream has any.
   */
  readonly stderr = new PassThrough();
  /** mpv logs to stdout with the terminal on, so the real spawn pipes that too. */
  readonly stdout = new PassThrough();

  /** Write a line the way mpv writes one. */
  sayOnStdout(text: string): void {
    setImmediate(() => this.stdout.write(text));
  }

  say(text: string): void {
    // Arrives a moment later, as a pipe's contents do: output written just before an exit is
    // read after the `exit` event, not before it.
    setImmediate(() => this.stderr.write(text));
  }

  kill(signal?: NodeJS.Signals): boolean {
    this.killSignals.push(signal);
    this.killed = true;
    // A real child exits asynchronously after a signal.
    setTimeout(() => this.exit(0), 0);
    return true;
  }

  /**
   * Simulate the process ending, as a crash or after a kill.
   *
   * As a real child does: `exit` first, and `close` only once stderr has been read to its end,
   * so output still in the pipe at `exit` arrives after it.
   */
  exit(code: number | null, signal: NodeJS.Signals | null = null): void {
    if (this.exitCode !== null || this.signalCode !== null) return;
    this.exitCode = code;
    this.signalCode = signal;
    this.emit("exit", code, signal);
    let ended = 0;
    const onEnd = () => {
      ended += 1;
      if (ended === 2) this.emit("close", code, signal);
    };
    this.stderr.once("end", onEnd);
    this.stdout.once("end", onEnd);
    // After what `say` queued before it, as a pipe closes after its contents are read.
    setImmediate(() => {
      this.stderr.end();
      this.stdout.end();
    });
  }
}

/** An MpvClient stand-in that records what it was asked to do. */
class FakeClient extends EventEmitter {
  readonly commands: unknown[][] = [];
  readonly observed: string[] = [];
  connected = false;
  connectFailures = 0;
  closed = false;
  private handlers = new Map<string, (value: unknown) => void>();

  constructor(readonly socketPath: string) {
    super();
  }

  async connect(): Promise<void> {
    if (this.connectFailures > 0) {
      this.connectFailures -= 1;
      throw new Error("ENOENT: socket not there yet");
    }
    this.connected = true;
  }

  close(): void {
    this.closed = true;
    this.connected = false;
  }

  /**
   * Filters FFmpeg would refuse to build. Like mpv 0.37: at idle `af add` only stores the filter
   * and always succeeds; the graph is built at `loadfile`, where a bad stored filter fails the
   * file; while a file plays, a bad `af add` returns an error and is not kept.
   */
  rejectedFilters = new Set<string>();
  storedFilters: string[] = [];
  private filePlaying = false;

  async command(command: unknown[]): Promise<unknown> {
    this.commands.push(command);
    if (command[0] === "af" && command[1] === "add") {
      const filter = String(command[2]);
      if (this.filePlaying && this.rejectedFilters.has(filter)) throw new Error("error running command");
      this.storedFilters.push(filter);
    }
    return null;
  }

  async observeProperty(name: string, handler: (value: unknown) => void): Promise<() => Promise<void>> {
    this.observed.push(name);
    this.handlers.set(name, handler);
    return async () => {
      this.handlers.delete(name);
    };
  }

  /** Push a property change the way mpv would. */
  emitProperty(name: string, value: unknown): void {
    this.handlers.get(name)?.(value);
  }

  /** Answer `loadfile` with a playlist entry id, as mpv does; off, it answers nothing. */
  returnEntryIds = false;
  private nextEntryId = 1;
  /** When set, each `loadfile` waits on the next of these before answering. */
  loadGates: Array<Promise<void>> = [];
  async loadFile(file: string, mode = "replace"): Promise<number | undefined> {
    this.commands.push(["loadfile", file, mode]);
    if (this.storedFilters.some((f) => this.rejectedFilters.has(f))) {
      throw new Error("no audio or video data played");
    }
    this.filePlaying = true;
    const gate = this.loadGates.shift();
    if (gate) await gate;
    return this.returnEntryIds ? this.nextEntryId++ : undefined;
  }
  async stop(): Promise<void> {
    this.commands.push(["stop"]);
  }
  async seek(seconds: number, mode = "absolute"): Promise<void> {
    this.commands.push(["seek", seconds, mode]);
  }
  async setPaused(paused: boolean): Promise<void> {
    this.commands.push(["set_property", "pause", paused]);
  }
  /** What mpv answers a `time-pos` read with; null by default, as before a position exists. */
  settledTimePos: number | null = null;
  /** When set, a `time-pos` read waits on it (a never-settling promise models a stuck mpv). */
  timePosGate: Promise<unknown> | null = null;
  /** What each `idle-active` read gets, in turn (then it answers): a hung mpv never answers (HARDEN-05). */
  idleActiveScript: Array<"answer" | "hang"> = [];
  /** How many `idle-active` reads have been made. */
  idleActiveReads = 0;
  /** Set to make every `idle-active` read hang from now on. */
  silent = false;
  /** The request timeout each `idle-active` read was given. */
  idleActiveTimeouts: Array<number | undefined> = [];
  async getProperty(name: string, timeoutMs?: number): Promise<unknown> {
    this.commands.push(["get_property", name]);
    if (name === "idle-active") {
      this.idleActiveTimeouts.push(timeoutMs);
      this.idleActiveReads += 1;
      const next = this.idleActiveScript.shift();
      if (this.silent || next === "hang") return new Promise(() => undefined);
      return false;
    }
    if (this.timePosGate) return this.timePosGate;
    return name === "time-pos" ? this.settledTimePos : null;
  }
  async setVolume(volume: number): Promise<void> {
    this.commands.push(["set_property", "volume", volume]);
  }
  async setMuted(muted: boolean): Promise<void> {
    this.commands.push(["set_property", "mute", muted]);
  }
  async setAudioDevice(device: string): Promise<void> {
    this.commands.push(["set_property", "audio-device", device]);
  }
  async setAudioExclusive(exclusive: boolean): Promise<void> {
    this.commands.push(["set_property", "audio-exclusive", exclusive]);
  }
  async getAudioDeviceList(): Promise<Array<{ name: string; description: string }>> {
    this.commands.push(["get_property", "audio-device-list"]);
    return this.devices;
  }
  /** What this fake pretends the machine has plugged in. */
  devices: Array<{ name: string; description: string }> = [
    { name: "auto", description: "Autoselect device" },
    { name: "wasapi/{interface}", description: "Speakers (Focusrite USB Audio)" },
  ];
}

interface Harness {
  supervisor: PlayerSupervisor;
  children: FakeChild[];
  clients: FakeClient[];
  spawnCalls: Array<{ binary: string; args: string[] }>;
}

function harness(
  overrides: {
    exists?: (candidate: string) => boolean;
    spawnThrows?: Error;
    connectFailures?: number;
    maxRestartAttempts?: number;
    stableUptimeMs?: number;
    reporter?: ProcessReporter;
    /** Replaces the heartbeat's timings (HARDEN-05). */
    heartbeat?: { intervalMs?: number; timeoutMs?: number; maxMisses?: number };
    /** Called with each child as it is spawned, and its index; for tests that make one misbehave. */
    onSpawn?: (child: FakeChild, index: number) => void;
    /** Exclusive output exists only on some platforms (PLAYER-11, DEC-055). */
    platform?: NodeJS.Platform;
    /** Replaces the import-table diagnosis of a loader failure (ELECTRON-C). */
    findMissingDlls?: (exePath: string) => { missing: string[]; missingDelay: string[] };
  } = {},
): Harness {
  const children: FakeChild[] = [];
  const clients: FakeClient[] = [];
  const spawnCalls: Array<{ binary: string; args: string[] }> = [];

  const supervisor = new PlayerSupervisor({
    packaged: false,
    repoRoot: "/repo",
    platform: overrides.platform ?? "linux",
    arch: "x64",
    env: {},
    exists: overrides.exists ?? (() => true),
    connectAttempts: 3,
    connectRetryMs: 1,
    restartBackoffMs: [1, 1, 1],
    maxRestartAttempts: overrides.maxRestartAttempts,
    stableUptimeMs: overrides.stableUptimeMs,
    reporter: overrides.reporter,
    heartbeat: overrides.heartbeat,
    findMissingDlls: overrides.findMissingDlls,
    positionPushIntervalMs: 5,
    createSocketPath: () => `/tmp/sock-${children.length}`,
    spawn: ((binary: string, args: string[]) => {
      if (overrides.spawnThrows) throw overrides.spawnThrows;
      spawnCalls.push({ binary, args });
      const child = new FakeChild();
      children.push(child);
      overrides.onSpawn?.(child, children.length - 1);
      return child;
    }) as never,
    createClient: ((socketPath: string) => {
      const client = new FakeClient(socketPath);
      client.connectFailures = overrides.connectFailures ?? 0;
      clients.push(client);
      return client;
    }) as never,
  });

  return { supervisor, children, clients, spawnCalls };
}

const settle = (ms = 20) => new Promise((resolve) => setTimeout(resolve, ms));

/** Wait for `condition`, by polling; the wait is bounded and fails loudly. */
async function until(condition: () => boolean, ms = 2000): Promise<void> {
  const deadline = Date.now() + ms;
  while (!condition()) {
    if (Date.now() > deadline) throw new Error("timed out waiting");
    await new Promise((resolve) => setTimeout(resolve, 2));
  }
}


const supervisors: PlayerSupervisor[] = [];
afterEach(async () => {
  vi.useRealTimers();
  for (const s of supervisors.splice(0)) await s.dispose().catch(() => undefined);
});

describe("wall-clock step backwards during playback", () => {
  it("keeps pushing the position after the clock steps back one hour", async () => {
    const h = harness();
    supervisors.push(h.supervisor);
    await h.supervisor.play("/music/a.flac");
    const seen: Array<number | null> = [];
    h.supervisor.onSnapshot((s) => seen.push(s.playback.positionSeconds));

    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date", "performance"] });
    h.clients[0].emitProperty("time-pos", 1);
    vi.advanceTimersByTime(100);
    // The wall clock is corrected one hour back while the track keeps playing.
    vi.setSystemTime(Date.now() - 60 * 60 * 1000);
    for (let i = 2; i <= 30; i += 1) {
      h.clients[0].emitProperty("time-pos", i);
      vi.advanceTimersByTime(250);
    }
    // ~7 s of playback later the renderer must have been told a position near 30.
    expect(seen.at(-1)).toBe(30);
  });

  it("keeps pushing loudness levels after the clock steps back one hour", async () => {
    const h = harness();
    supervisors.push(h.supervisor);
    await h.supervisor.play("/music/a.flac");
    h.clients[0].emit("event", { event: "file-loaded" });
    await new Promise((r) => setTimeout(r, 10));
    const got: number[] = [];
    h.supervisor.onLevels((r) => got.push(r.rmsDb));
    const reading = (rms: string) => ({ "lavfi.astats.Overall.RMS_level": rms, "lavfi.astats.Overall.Peak_level": "-1" });

    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date", "performance"] });
    h.clients[0].emitProperty("af-metadata/crowd", reading("-20"));
    vi.advanceTimersByTime(100);
    vi.setSystemTime(Date.now() - 60 * 60 * 1000);
    for (let i = 0; i < 50; i += 1) {
      h.clients[0].emitProperty("af-metadata/crowd", reading(String(-30 - (i % 10))));
      vi.advanceTimersByTime(40);
    }
    // 2 s of metering at 30/s: dozens of readings expected, not one.
    expect(got.length).toBeGreaterThan(10);
  });
});
