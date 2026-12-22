import { EventEmitter } from "node:events";
import { PassThrough } from "node:stream";
import { afterEach, describe, expect, it } from "vitest";

import { PlaybackController, samePath } from "./playbackController";
import { PlayerSupervisor } from "./playerSupervisor";

/**
 * the bar's Play button (and the media key, and Space) call `togglePause` only.
 * After playback stopped while the queue still has a current track, toggling the pause of an
 * idle mpv plays nothing:
 *  - mpv crashed and the supervisor restarted it (queue still names the track, the bar still
 *    shows its title and an enabled Play button): Play does nothing, a second press shows
 *    "playing" with no sound.
 *  - every track failed ("N tracks could not be played - playback stopped"): DEC-054 says
 *    failure is transient, the drive may be back, but Play never loads the track again.
 */

class FakeChild extends EventEmitter {
  exitCode: number | null = null;
  signalCode: NodeJS.Signals | null = null;
  readonly stderr = new PassThrough();
  readonly stdout = new PassThrough();
  kill(): boolean {
    setTimeout(() => this.exit(0), 0);
    return true;
  }
  exit(code: number | null): void {
    if (this.exitCode !== null) return;
    this.exitCode = code;
    this.emit("exit", code, null);
    setImmediate(() => {
      this.stderr.end();
      this.stdout.end();
      this.emit("close", code, null);
    });
  }
}

class FakeClient extends EventEmitter {
  readonly commands: unknown[][] = [];
  private handlers = new Map<string, (value: unknown) => void>();
  private nextEntry = 1;
  loadError: Error | null = null;
  async connect() {}
  close() {}
  async command(c: unknown[]) {
    this.commands.push(c);
    return null;
  }
  async observeProperty(name: string, handler: (value: unknown) => void) {
    this.handlers.set(name, handler);
    return async () => undefined;
  }
  emitProperty(name: string, value: unknown) {
    this.handlers.get(name)?.(value);
  }
  async loadFile(file: string, mode = "replace", start?: { seconds: number }) {
    if (this.loadError) throw this.loadError;
    this.commands.push(start ? ["loadfile", file, mode, start] : ["loadfile", file, mode]);
    return this.nextEntry++;
  }
  async stop() {
    this.commands.push(["stop"]);
  }
  async seek() {}
  async setPaused(paused: boolean) {
    this.commands.push(["set_property", "pause", paused]);
  }
  async getProperty() {
    return null;
  }
  async setVolume() {}
  async setMuted() {}
  async setAudioDevice() {}
  async setAudioExclusive() {}
  async getAudioDeviceList() {
    return [];
  }
}

const supervisors: PlayerSupervisor[] = [];
afterEach(async () => {
  for (const s of supervisors.splice(0)) await s.dispose();
});

function harness() {
  const children: FakeChild[] = [];
  const clients: FakeClient[] = [];
  const supervisor = new PlayerSupervisor({
    packaged: false,
    repoRoot: "/repo",
    platform: "linux",
    arch: "x64",
    env: {},
    exists: () => true,
    connectAttempts: 3,
    connectRetryMs: 1,
    restartBackoffMs: [1, 1, 1],
    positionPushIntervalMs: 5,
    heartbeat: { intervalMs: 60_000 },
    createSocketPath: () => `/tmp/sock-${children.length}`,
    spawn: (() => {
      const child = new FakeChild();
      children.push(child);
      return child;
    }) as never,
    createClient: (() => {
      const client = new FakeClient();
      clients.push(client);
      return client;
    }) as never,
  });
  supervisors.push(supervisor);
  return { supervisor, children, clients };
}

const settle = (ms = 40) => new Promise((resolve) => setTimeout(resolve, ms));
const loads = (client: FakeClient | undefined) =>
  (client?.commands ?? []).filter((c) => c[0] === "loadfile" && c[2] === "replace").map((c) => c[1]);

describe("Play after mpv crashed and came back", () => {
  it("pressing Play (togglePause) plays the track the bar still shows", async () => {
    const { supervisor, children, clients } = harness();
    const controller = new PlaybackController(supervisor);
    await controller.playQueue([{ filePath: "/music/a.flac", title: "a" }], 0);

    children[0]!.exit(1); // mpv crashes mid-track
    await settle();
    expect(supervisor.getStatus().running).toBe(true); // restarted, idle
    // The bar still names the track, so its Play button is enabled.
    expect(controller.snapshot().queue.currentItem?.title).toBe("a");

    await controller.togglePause(); // the bar's Play button / Space / media key
    await settle(10);

    const snap = controller.snapshot();
    // Either it loaded the track again, or it must not claim to be playing.
    const reloaded = loads(clients.at(-1)).includes("/music/a.flac");
    expect(reloaded).toBe(true);
    expect(snap.playback.playing).toBe(true);
  });
});

describe("Play after every track failed and playback stopped", () => {
  it("pressing Play tries the current track again (DEC-054: failure is transient)", async () => {
    const { supervisor, clients } = harness();
    const controller = new PlaybackController(supervisor, { failureWindowMs: 5 });
    await controller.playQueue([{ filePath: "/media/usb/a.flac", title: "a" }], 0);
    const client = clients[0]!;

    // mpv cannot open the file (drive unplugged) and goes idle.
    client.emit("end-file", { reason: "error", playlistEntryId: 1, error: "loading failed" });
    client.emitProperty("idle-active", true);
    await settle(20);
    expect(supervisor.getSnapshot().playback.filePath).toBeNull(); // stopped
    // The queue still names the track: the bar keeps it, with Play enabled.
    expect(controller.snapshot().queue.currentItem?.title).toBe("a");

    // Drive plugged back in; user presses Play.
    await controller.togglePause();
    await settle(10);

    expect(loads(client)).toEqual(["/media/usb/a.flac", "/media/usb/a.flac"]);
    // The row is a track being tried again, not one still marked failed.
    const item = controller.snapshot().queue.currentItem;
    expect(item?.status).toBe("playing");
    expect(item?.failure).toBeUndefined();
  });
});

describe("Play while a tag write holds the file (release to reacquire)", () => {
  it("does not load the file, and reacquire still brings it back", async () => {
    const { supervisor, clients } = harness();
    const controller = new PlaybackController(supervisor);
    await controller.playQueue([{ filePath: "/music/a.flac", title: "a" }], 0);
    const client = clients[0]!;
    const release = await controller.releaseFiles(new Set([samePath("/music/a.flac")]));
    client.commands.length = 0;

    await controller.togglePause();
    await controller.resume();
    expect(client.commands).toEqual([]);

    await controller.reacquire(release!);
    expect(loads(client)).toEqual(["/music/a.flac"]);
  });

  it("works again once the write is over", async () => {
    const { supervisor, clients } = harness();
    const controller = new PlaybackController(supervisor);
    await controller.playQueue([{ filePath: "/music/a.flac", title: "a" }], 0);
    const release = await controller.releaseFiles(new Set([samePath("/music/a.flac")]));
    await controller.reacquire(release!);
    await controller.stop();

    await controller.togglePause();

    expect(loads(clients[0])).toHaveLength(3);
  });
});

describe("Reacquiring a track after a tag write (Q6)", () => {
  it("pauses globally before loading at the position, so no per-file pause outlives the track", async () => {
    const { supervisor, clients } = harness();
    await supervisor.play("/music/a.flac", { seconds: 42.5, paused: true });
    const client = clients[0]!;

    expect(client.commands.filter((c) => c[0] === "loadfile" || c[1] === "pause")).toEqual([
      ["set_property", "pause", true],
      ["loadfile", "/music/a.flac", "replace", { seconds: 42.5 }],
    ]);
    const playback = supervisor.getSnapshot().playback;
    expect(playback).toMatchObject({ paused: true, playing: false, positionSeconds: 42.5 });
  });

  it("does not claim a file is loaded when the load fails", async () => {
    const { supervisor, clients } = harness();
    await supervisor.play("/music/a.flac");
    clients[0]!.loadError = new Error("invalid parameter");

    await expect(supervisor.play("/music/b.flac", { seconds: 3, paused: false })).rejects.toThrow(
      "invalid parameter",
    );

    expect(supervisor.getSnapshot().playback).toMatchObject({
      filePath: null,
      playing: false,
      positionSeconds: null,
    });
  });
});
