import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  INSTALL_LOG_NAME,
  INSTALLER_STARTED_LINE,
  WATCH_SCRIPT,
  leftoversIn,
  listWindowsProcesses,
  makeInstallLog,
  quoteWindowsArg,
  spawnInstallerWatched,
  stopLeftovers,
  type SpawnDetached,
} from "./windowsInstall";

const made: string[] = [];
afterEach(() => {
  for (const dir of made.splice(0)) fs.rmSync(dir, { recursive: true, force: true });
});

describe("the install log", () => {
  it("starts afresh for each install and appends after, with a time on each line", () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "cuepoint-install-log-"));
    made.push(dir);
    const log = makeInstallLog(path.join(dir, "updates"), () => new Date("2026-12-02T04:00:00Z"));
    log.start("first install");
    log.write("a line");
    log.start("second install");
    log.write("another");
    expect(log.path).toBe(path.join(dir, "updates", INSTALL_LOG_NAME));
    expect(fs.readFileSync(log.path, "utf8")).toBe(
      "2026-12-02T04:00:00.000Z second install\n2026-12-02T04:00:00.000Z another\n",
    );
  });

  it("never throws when it cannot write", () => {
    const log = makeInstallLog("\0not a folder");
    expect(() => log.start("x")).not.toThrow();
    expect(() => log.write("y")).not.toThrow();
  });
});

describe("leftover processes", () => {
  const dir = "C:\\Users\\Max Mustermann\\AppData\\Local\\Programs\\CuePoint";
  const exe = `${dir}\\CuePoint.exe`;
  const running = [
    { pid: 1, path: exe }, // this app
    { pid: 2, path: `${dir}\\CuePoint.exe` }, // a helper: the installer closes those
    { pid: 3, path: `${dir}\\resources\\engine\\cuepoint-engine.exe` },
    { pid: 4, path: `${dir.toLowerCase()}\\resources\\player\\mpv.exe` },
    { pid: 5, path: "C:\\Program Files\\mpv\\mpv.exe" }, // someone's own mpv
    { pid: 6, path: `${dir}2\\other.exe` }, // a folder that only starts the same
  ];

  it("are the programs from the install folder other than the app and this process", () => {
    expect(leftoversIn(dir, exe, 1, running).map((p) => p.pid)).toEqual([3, 4]);
    expect(leftoversIn(`${dir}\\`, exe, 1, running).map((p) => p.pid)).toEqual([3, 4]);
  });

  it("are each stopped with their tree, and noted", () => {
    const lines: string[] = [];
    const run = vi.fn(() => ({ status: 0, stdout: "" }));
    const left = stopLeftovers(
      { installDir: dir, ownExe: exe, ownPid: 1, log: (line) => lines.push(line) },
      { list: () => running, run },
    );
    expect(left.map((p) => p.pid)).toEqual([3, 4]);
    expect(run.mock.calls).toEqual([
      ["taskkill", ["/T", "/F", "/PID", "3"]],
      ["taskkill", ["/T", "/F", "/PID", "4"]],
    ]);
    expect(lines).toEqual([
      "still running: cuepoint-engine.exe (pid 3), stopped",
      "still running: mpv.exe (pid 4), stopped",
    ]);
  });

  it("notes a stop that failed and one that found nothing, and a list that could not be made", () => {
    const lines: string[] = [];
    const log = (line: string) => lines.push(line);
    stopLeftovers({ installDir: dir, ownExe: exe, ownPid: 1, log }, { list: () => running.slice(2, 3), run: () => ({ status: 128, stdout: "" }) });
    stopLeftovers({ installDir: dir, ownExe: exe, ownPid: 1, log }, { list: () => running.slice(0, 2) });
    stopLeftovers({ installDir: dir, ownExe: exe, ownPid: 1, log }, { list: () => null });
    expect(lines).toEqual([
      "still running: cuepoint-engine.exe (pid 3), could not be stopped (exit 128)",
      "no CuePoint process left running besides the app",
      "could not list running processes; the installer closes what it can",
    ]);
  });

  it("are read from PowerShell's JSON, one row or many", () => {
    const answer = (stdout: string) => () => ({ status: 0, stdout });
    expect(listWindowsProcesses(answer('[{"ProcessId":3,"ExecutablePath":"C:\\\\a.exe"},{"ProcessId":"x"}]'))).toEqual([
      { pid: 3, path: "C:\\a.exe" },
    ]);
    expect(listWindowsProcesses(answer('{"ProcessId":4,"ExecutablePath":"C:\\\\b.exe"}'))).toEqual([{ pid: 4, path: "C:\\b.exe" }]);
    expect(listWindowsProcesses(answer(""))).toEqual([]);
    expect(listWindowsProcesses(answer("not json"))).toBeNull();
    expect(listWindowsProcesses(() => ({ status: 1, stdout: "" }))).toBeNull();
    expect(listWindowsProcesses(() => ({ status: null, stdout: "", error: new Error("ENOENT") }))).toBeNull();
  });
});

describe("the installer's command line", () => {
  // libuv's quote_cmd_arg, which is what `spawn` gave the installer before.
  it.each([
    ["--updated", "--updated"],
    ["/S", "/S"],
    ["", '""'],
    ["--package-file=C:\\Users\\Max Mustermann\\x.7z", '"--package-file=C:\\Users\\Max Mustermann\\x.7z"'],
    ["no slash here", '"no slash here"'],
    ['say "hi"', '"say \\"hi\\""'],
    ["C:\\dir with space\\", '"C:\\dir with space\\\\"'],
  ])("%s is %s", (arg, expected) => {
    expect(quoteWindowsArg(arg)).toBe(expected);
  });

  it("the watcher script has no double quote, so it reaches PowerShell as one argument unchanged", () => {
    expect(WATCH_SCRIPT).not.toContain('"');
    expect(WATCH_SCRIPT).toContain("$p.WaitForExit()");
    expect(WATCH_SCRIPT).toContain("installer exited with code");
    expect(WATCH_SCRIPT).not.toMatch(/\{;|;\s*\}/);
  });
});

describe("the watched installer", () => {
  function fakeSpawn(pid: number | undefined, error?: Error) {
    const calls: Array<{ command: string; args: string[]; env: NodeJS.ProcessEnv; detached?: boolean; windowsHide?: boolean }> = [];
    const exits: Array<(code: number | null) => void> = [];
    const spawnImpl: SpawnDetached = (command, args, options) => {
      calls.push({ command, args, env: options.env as NodeJS.ProcessEnv, detached: options.detached, windowsHide: options.windowsHide });
      return {
        pid,
        on: ((event: string, listener: (arg: never) => void) => {
          if (event === "error" && error) queueMicrotask(() => listener(error as never));
          if (event === "exit") exits.push(listener as (code: number | null) => void);
        }) as never,
        unref: () => undefined,
      };
    };
    return { calls, spawnImpl, exit: (code: number | null) => exits.forEach((listener) => listener(code)) };
  }

  const fast = { waitMs: 200, pollMs: 5 };

  it("starts PowerShell through cmd.exe with the installer, its arguments and the log in the environment", async () => {
    const { calls, spawnImpl } = fakeSpawn(321);
    const fallback = vi.fn(async () => true);
    const lines: string[] = [];
    const started = await spawnInstallerWatched(
      "C:\\Users\\Max Mustermann\\AppData\\Local\\cuepoint-updater\\pending\\setup.exe",
      ["--updated", "/S", "--force-run", "--package-file=C:\\Users\\Max Mustermann\\x.7z"],
      {
        logPath: "C:\\log\\install.log",
        log: (line) => lines.push(line),
        fallback,
        env: { PATH: "x" },
        spawnImpl,
        readLog: () => `${INSTALLER_STARTED_LINE} 4242`,
        ...fast,
      },
    );
    expect(started).toBe(true);
    expect(fallback).not.toHaveBeenCalled();
    expect(calls).toHaveLength(1);
    // ELECTRON-F: PowerShell started straight from the windowless app ran nothing.
    expect(calls[0]!.command).toBe("cmd.exe");
    expect(calls[0]!.args.slice(0, 3)).toEqual(["/d", "/c", "powershell.exe"]);
    expect(calls[0]!.args.at(-1)).toBe(WATCH_SCRIPT);
    // Attached and hidden: a detached cmd.exe has no console, so PowerShell opened a visible one.
    expect(calls[0]!.detached).toBe(false);
    expect(calls[0]!.windowsHide).toBe(true);
    expect(calls[0]!.env).toMatchObject({
      PATH: "x",
      CUEPOINT_INSTALL_LOG: "C:\\log\\install.log",
      CUEPOINT_INSTALL_FILE: "C:\\Users\\Max Mustermann\\AppData\\Local\\cuepoint-updater\\pending\\setup.exe",
      CUEPOINT_INSTALL_ARGS: '--updated /S --force-run "--package-file=C:\\Users\\Max Mustermann\\x.7z"',
    });
    // The user's folder stays out of the log line.
    expect(lines).toEqual(["starting setup.exe --updated /S --force-run --package-file=…"]);
  });

  it("the watcher script has no percent sign, which cmd.exe would expand even inside quotes", () => {
    expect(WATCH_SCRIPT).not.toContain("%");
  });

  it("starts the installer directly when the watcher ends without starting it (ELECTRON-F)", async () => {
    const { spawnImpl, exit } = fakeSpawn(321);
    const fallback = vi.fn(async () => true);
    const lines: string[] = [];
    const pending = spawnInstallerWatched("C:\\setup.exe", ["--updated", "/S"], {
      logPath: "x",
      log: (line) => lines.push(line),
      fallback,
      spawnImpl,
      readLog: () => "2026-12-19T22:42:37Z starting setup.exe --updated /S",
      ...fast,
    });
    exit(0);
    await expect(pending).resolves.toBe(true);
    expect(fallback).toHaveBeenCalledWith("C:\\setup.exe", ["--updated", "/S"]);
    expect(lines.at(-1)).toBe("the watcher ended without starting the installer (exit 0); starting the installer directly");
  });

  it("leaves a watcher that started the installer alone, also when it ends", async () => {
    const { spawnImpl, exit } = fakeSpawn(321);
    const fallback = vi.fn(async () => true);
    let log = "";
    const pending = spawnInstallerWatched("C:\\setup.exe", [], {
      logPath: "x",
      log: () => undefined,
      fallback,
      spawnImpl,
      readLog: () => log,
      ...fast,
    });
    log = `${INSTALLER_STARTED_LINE} 77`;
    await expect(pending).resolves.toBe(true);
    exit(0);
    expect(fallback).not.toHaveBeenCalled();
  });

  it("leaves a slow watcher to finish rather than start a second installer", async () => {
    const { spawnImpl } = fakeSpawn(321);
    const fallback = vi.fn(async () => true);
    const lines: string[] = [];
    await expect(
      spawnInstallerWatched("C:\\setup.exe", [], {
        logPath: "x",
        log: (line) => lines.push(line),
        fallback,
        spawnImpl,
        readLog: () => "",
        waitMs: 30,
        pollMs: 5,
      }),
    ).resolves.toBe(true);
    expect(fallback).not.toHaveBeenCalled();
    expect(lines.at(-1)).toBe("the watcher has not started the installer after 30 ms; leaving it to finish");
  });

  it("starts the installer directly when the watcher cannot start", async () => {
    const { spawnImpl } = fakeSpawn(undefined, new Error("spawn cmd.exe ENOENT"));
    const fallback = vi.fn(async () => true);
    const lines: string[] = [];
    const started = await spawnInstallerWatched("C:\\setup.exe", ["--updated"], {
      logPath: "x",
      log: (line) => lines.push(line),
      fallback,
      spawnImpl,
      ...fast,
    });
    expect(started).toBe(true);
    expect(fallback).toHaveBeenCalledWith("C:\\setup.exe", ["--updated"]);
    expect(lines.at(-1)).toBe("the watcher could not start (spawn cmd.exe ENOENT); starting the installer directly");
  });

  it("starts the installer directly when spawning throws, and passes on the fallback's failure", async () => {
    const spawnImpl: SpawnDetached = () => {
      throw new Error("EPERM");
    };
    const fallback = vi.fn(async () => {
      throw new Error("installer missing");
    });
    await expect(
      spawnInstallerWatched("C:\\setup.exe", [], { logPath: "x", log: () => undefined, fallback, spawnImpl }),
    ).rejects.toThrow("installer missing");
    expect(fallback).toHaveBeenCalledTimes(1);
  });
});
