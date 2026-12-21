/**
 * The Windows half of an update's install that leaves a trace (ELECTRON-F).
 *
 * `electron-updater` starts the NSIS installer silently and the app exits; the installer
 * keeps no log, and nothing waited for it. When an update did not take, the next launch
 * could only say "did not install". This file gives that report the facts:
 *
 * - `makeInstallLog` writes `updates/install.log` (the file the Mac script writes, and
 *   `readInstallLog` already attaches): what was started, with what, and what came back.
 * - `stopLeftovers` stops any CuePoint process still running from the install folder
 *   (an engine or a player that outlived its stop) before the installer starts, since
 *   those hold the files it has to replace. CuePoint.exe itself is left to the installer,
 *   which closes the app's own processes.
 * - `spawnInstallerWatched` starts the installer through PowerShell, which waits for it
 *   and writes its exit code to the log. When PowerShell cannot start, or ends without
 *   starting the installer, the installer is started directly, so an install never does
 *   less than it did.
 *
 * PowerShell is started through `cmd.exe`: Windows PowerShell 5.1 started straight from a
 * windowless app with `detached` (no console) exits at once with code 0 and runs nothing,
 * so the 1.0.5 and 1.0.6 updaters never started an installer at all (ELECTRON-F, seen on
 * a Windows 11 PC 2026-12-21; through `cmd.exe /d /c` it ran and logged the exit code).
 *
 * `cmd.exe` is started attached (not `detached`) with `windowsHide`: it gets a hidden console
 * that PowerShell shares, so no window shows (a detached `cmd.exe` has no console, and the
 * PowerShell it starts opened a visible Terminal window for the whole install). The attached
 * `cmd.exe` is in libuv's kill-on-close job and goes with the app, but the job lets the
 * processes it starts break away, so PowerShell and the installer outlive the quit (tested
 * on the same PC: no window, exit code logged after the app had gone).
 */
import { spawn, spawnSync, type SpawnOptions } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

export const INSTALL_LOG_NAME = "install.log";

export interface InstallLog {
  /** Starts a new log for this install; the last one's lines are dropped. */
  start: (line: string) => void;
  write: (line: string) => void;
  path: string;
}

/** `updates/install.log`. Writing it never throws: a log that cannot be written loses its lines only. */
export function makeInstallLog(updatesDir: string, now: () => Date = () => new Date()): InstallLog {
  const file = path.join(updatesDir, INSTALL_LOG_NAME);
  const stamp = (line: string) => `${now().toISOString()} ${line}\n`;
  return {
    path: file,
    start: (line) => {
      try {
        fs.mkdirSync(updatesDir, { recursive: true });
        fs.writeFileSync(file, stamp(line));
      } catch {
        // Lines only.
      }
    },
    write: (line) => {
      try {
        fs.appendFileSync(file, stamp(line));
      } catch {
        // Lines only.
      }
    },
  };
}

export interface WindowsProcess {
  pid: number;
  path: string;
}

export type RunCapture = (command: string, args: string[]) => { status: number | null; stdout: string; error?: Error };

const runCapture: RunCapture = (command, args) => {
  const result = spawnSync(command, args, {
    encoding: "utf8",
    stdio: ["ignore", "pipe", "ignore"],
    windowsHide: true,
    timeout: 8_000,
  });
  return { status: result.status, stdout: typeof result.stdout === "string" ? result.stdout : "", error: result.error };
};

/** Every process with its program's path, or null when they could not be listed. */
export function listWindowsProcesses(run: RunCapture = runCapture): WindowsProcess[] | null {
  const result = run("powershell.exe", [
    "-NoProfile",
    "-NonInteractive",
    "-Command",
    "Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath } | Select-Object ProcessId,ExecutablePath | ConvertTo-Json -Compress",
  ]);
  if (result.error || result.status !== 0) return null;
  let parsed: unknown;
  try {
    parsed = JSON.parse(result.stdout.trim() || "[]");
  } catch {
    return null;
  }
  const rows = Array.isArray(parsed) ? parsed : [parsed];
  const found: WindowsProcess[] = [];
  for (const row of rows) {
    if (row && typeof row === "object") {
      const { ProcessId, ExecutablePath } = row as { ProcessId?: unknown; ExecutablePath?: unknown };
      if (typeof ProcessId === "number" && typeof ExecutablePath === "string") {
        found.push({ pid: ProcessId, path: ExecutablePath });
      }
    }
  }
  return found;
}

/**
 * The processes running a program from `installDir` other than this app's own executable
 * (its helpers share that name, and the installer closes those itself) and this process.
 */
export function leftoversIn(installDir: string, ownExe: string, ownPid: number, processes: WindowsProcess[]): WindowsProcess[] {
  const folder = installDir.replace(/[\\/]+$/, "").toLowerCase() + "\\";
  const ownName = path.win32.basename(ownExe).toLowerCase();
  return processes.filter((proc) => {
    const where = proc.path.replace(/\//g, "\\").toLowerCase();
    return proc.pid !== ownPid && where.startsWith(folder) && path.win32.basename(where) !== ownName;
  });
}

/**
 * Stops what still runs from the install folder before the installer replaces its files,
 * and says so in the log. Best effort: a list or a kill that fails is noted and the
 * install goes ahead.
 */
export function stopLeftovers(
  options: { installDir: string; ownExe: string; ownPid: number; log: (line: string) => void },
  { list = listWindowsProcesses, run = runCapture }: { list?: () => WindowsProcess[] | null; run?: RunCapture } = {},
): WindowsProcess[] {
  const all = list();
  if (all === null) {
    options.log("could not list running processes; the installer closes what it can");
    return [];
  }
  const left = leftoversIn(options.installDir, options.ownExe, options.ownPid, all);
  if (left.length === 0) {
    options.log("no CuePoint process left running besides the app");
    return [];
  }
  for (const proc of left) {
    const result = run("taskkill", ["/T", "/F", "/PID", String(proc.pid)]);
    const outcome = !result.error && result.status === 0 ? "stopped" : `could not be stopped (${result.error?.message ?? `exit ${result.status}`})`;
    options.log(`still running: ${path.win32.basename(proc.path)} (pid ${proc.pid}), ${outcome}`);
  }
  return left;
}

/**
 * One argument as Windows programs read it back: libuv's own quoting (`quote_cmd_arg`), so
 * the installer gets the very command line `spawn` would have given it.
 */
export function quoteWindowsArg(arg: string): string {
  if (arg === "") return '""';
  if (!/[ \t"]/.test(arg)) return arg;
  if (!/["\\]/.test(arg)) return `"${arg}"`;
  const out: string[] = [];
  let quoteHit = true;
  for (let i = arg.length; i > 0; i -= 1) {
    const c = arg[i - 1]!;
    out.push(c);
    if (quoteHit && c === "\\") {
      out.push("\\");
    } else if (c === '"') {
      quoteHit = true;
      out.push("\\");
    } else {
      quoteHit = false;
    }
  }
  return `"${out.reverse().join("")}"`;
}

/**
 * The watcher: starts the program, waits for it, writes its exit code. No double quote in it,
 * so it reaches PowerShell as one argument unchanged; the paths travel in the environment.
 */
export const WATCH_SCRIPT = [
  "$ErrorActionPreference = 'Stop'",
  "$log = $env:CUEPOINT_INSTALL_LOG",
  "function Note($text) { try { Add-Content -LiteralPath $log -Value ((Get-Date).ToUniversalTime().ToString('o') + ' ' + $text) } catch {} }",
  "try {",
  "  $p = Start-Process -FilePath $env:CUEPOINT_INSTALL_FILE -ArgumentList $env:CUEPOINT_INSTALL_ARGS -PassThru",
  "  $null = $p.Handle",
  "  Note ('installer started, pid ' + $p.Id)",
  "  $p.WaitForExit()",
  "  Note ('installer exited with code ' + $p.ExitCode)",
  "} catch {",
  "  Note ('installer could not start: ' + $_.Exception.Message)",
  "  exit 1",
  "}",
].join("; ").replace(/\{; /g, "{ ").replace(/; \}/g, " }");

export type SpawnDetached = (command: string, args: string[], options: SpawnOptions) => {
  pid?: number;
  on: {
    (event: "error", listener: (error: Error) => void): unknown;
    (event: "exit", listener: (code: number | null) => void): unknown;
  };
  unref: () => void;
};

/** The watcher's own line once the installer runs (`WATCH_SCRIPT`). */
export const INSTALLER_STARTED_LINE = "installer started, pid";

/** How long the quit waits for the watcher to start the installer, or to end without doing so. */
export const WATCHER_START_WAIT_MS = 3_000;

/** The watcher's command: PowerShell through `cmd.exe` (see the top of this file). */
export function watcherCommand(): { command: string; args: string[] } {
  return {
    command: "cmd.exe",
    args: ["/d", "/c", "powershell.exe", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", WATCH_SCRIPT],
  };
}

/**
 * `electron-updater`'s `spawnLog`, watched: the same program and arguments, started by a
 * hidden PowerShell that writes the exit code to the log. Resolves true once the watcher has
 * started the installer (its line is in the log) or is still at it after `waitMs` (a slow
 * PowerShell is left to finish: a second installer must never start beside it). When the
 * watcher cannot start, or ends without starting the installer, `fallback` (the original
 * `spawnLog`) starts the program.
 */
export function spawnInstallerWatched(
  command: string,
  args: string[],
  options: {
    logPath: string;
    log: (line: string) => void;
    fallback: (command: string, args: string[]) => Promise<boolean>;
    env?: NodeJS.ProcessEnv;
    spawnImpl?: SpawnDetached;
    readLog?: () => string;
    waitMs?: number;
    pollMs?: number;
  },
): Promise<boolean> {
  const spawnImpl = options.spawnImpl ?? (spawn as unknown as SpawnDetached);
  const readLog =
    options.readLog ??
    (() => {
      try {
        return fs.readFileSync(options.logPath, "utf8");
      } catch {
        return "";
      }
    });
  const waitMs = options.waitMs ?? WATCHER_START_WAIT_MS;
  const pollMs = options.pollMs ?? 100;
  const argList = args.map(quoteWindowsArg).join(" ");
  options.log(`starting ${path.win32.basename(command)} ${args.map((arg) => (arg.startsWith("--package-file=") ? "--package-file=…" : arg)).join(" ")}`);
  const fallBack = (why: string): Promise<boolean> => {
    options.log(`${why}; starting the installer directly`);
    return options.fallback(command, args);
  };
  const installerStarted = () => readLog().includes(INSTALLER_STARTED_LINE);
  return new Promise<boolean>((resolve, reject) => {
    let settled = false;
    let timer: ReturnType<typeof setInterval> | undefined;
    const done = (promise: Promise<boolean>) => {
      if (settled) return;
      settled = true;
      if (timer !== undefined) clearInterval(timer);
      promise.then(resolve, reject);
    };
    try {
      const watcher = watcherCommand();
      const child = spawnImpl(watcher.command, watcher.args, {
        detached: false,
        stdio: "ignore",
        windowsHide: true,
        env: {
          ...(options.env ?? process.env),
          CUEPOINT_INSTALL_LOG: options.logPath,
          CUEPOINT_INSTALL_FILE: command,
          CUEPOINT_INSTALL_ARGS: argList,
        },
      });
      child.on("error", (error: Error) => done(fallBack(`the watcher could not start (${error.message})`)));
      child.on("exit", (code: number | null) => {
        if (installerStarted()) done(Promise.resolve(true));
        else done(fallBack(`the watcher ended without starting the installer (exit ${code ?? "unknown"})`));
      });
      child.unref();
      if (child.pid === undefined) return;
      const startedAt = Date.now();
      timer = setInterval(() => {
        if (installerStarted()) {
          done(Promise.resolve(true));
        } else if (Date.now() - startedAt >= waitMs) {
          options.log(`the watcher has not started the installer after ${waitMs} ms; leaving it to finish`);
          done(Promise.resolve(true));
        }
      }, pollMs);
      timer.unref?.();
    } catch (error) {
      done(fallBack(`the watcher could not start (${error instanceof Error ? error.message : String(error)})`));
    }
  });
}
