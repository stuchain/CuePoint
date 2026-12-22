/**
 * Electron main process — Spike S1: spawn engine and expose status to renderer.
 */
import { app, BrowserWindow, dialog, globalShortcut, ipcMain, Menu, nativeTheme, net, powerMonitor, safeStorage, screen, session, shell, systemPreferences } from "electron";
import type { IpcMainInvokeEvent } from "electron";
import { execFile, spawn } from "node:child_process";
import fs from "node:fs";
import { createRequire } from "node:module";
import os from "node:os";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { sweepTempFilesAsync, writeAtomic } from "./atomicWrite";
import { createOnceSweep } from "./engineTempCopies";
import { EngineSupervisor, engineNeedsStart, resolvePreloadPath, type EngineDiagnostics } from "./engineSupervisor";
import { RESTORE_FILES_LIMIT, TagWriteRelease } from "./tagWriteRelease";
import { BEATPORT_PARTITION, BeatportAuth, ElectronSignInHost } from "./beatportAuth";
import { beatportEndpoints } from "./beatportAuthRules";
import { BeatportSignInLog } from "./beatportSignInLog";
import { BEATPORT_TOKEN_FILE, BeatportTokenStore } from "./beatportTokenStore";
import { resolveAppIconPath } from "./appIcon";
import { installAppMenu, type MenuPlatform } from "./appMenu";
import { saveLogText } from "./logTextDialog";
import { applyAppUserModelId } from "./appUserModelId";
import { createLatestWins } from "./latestWins";
import { singleFlight } from "./singleFlight";
import { createSessionEnd } from "./sessionEnd";
import { installPermissionHandlers } from "./permissions";
import { beatportPageUrl, revealablePath } from "./externalLinks";
import { foundFilePath } from "./foundFile";
import { MediaKeyBinding } from "./mediaKeys";
import type { PlayerNotice } from "./playbackFailures";
import { PlaybackController } from "./playbackController";
import { queueTruncationMessage, resolveQueueFromView } from "./queueResolver";
import { chooseRekordboxExportDestination } from "./rekordboxExportDialog";
import { currentBuildInfo } from "./buildInfo";
import { isOwnPage, loadOwnPage } from "./navigationGuard";
import { createGpuCrashWatch, createSoftwareLaunchForget, startsWithoutAcceleration } from "./gpuFallback";
import { ErrorReportingChoice } from "./errorReporting";
import {
  addReportingToken,
  breadcrumb,
  mainReportingDsn,
  markQuitting,
  processReporter,
  reportOnce,
  reportProcessGone,
  reportUnexpected,
  setMemoryContext,
  setupMainReporting,
  wrapIpcHandler,
} from "./reporting";
import {
  PROCESS_LOOK_EVERY_MS,
  PROCESS_LOOK_TIMEOUT_MS,
  timedLookWanted,
  memoryPicture,
  noteJobs,
  noteProcessTable,
} from "./memoryPicture";
import { readProcessTableAsync } from "./processMemory";
import { MAIN_SETTINGS_FILE, MainSettingsStore } from "./mainSettings";
import {
  chooseSetListDestination,
  isFolder,
  rememberSetListFolder,
  setListFolderStore,
  type SetListFolderStore,
} from "./setListDialog";
import type { QueueItemInput, RepeatMode } from "./playbackQueue";
import type {
  LibraryBrowseParams,
  SetListDialogRequest,
  StatisticsPlaysParams,
} from "./engineClient";
import { resolvePlayerBinary } from "./playerLaunch";
import { PlayerSupervisor } from "./playerSupervisor";
import { QUIT_CLEANUP_TIMEOUT_MS, quitAfter } from "./quitAfter";
import { inFlight, callsBetween, setEngineCallSink } from "./engineCallTiming";
import { createMainLog, type MainLog } from "./mainLog";
import { createPageSwitchLog, type PageSwitchLog } from "./pageSwitchLog";
import { locateBundle, prepareMacUpdate, startInstall } from "./macInstaller";
import { createWindowFullScreen, type WindowFullScreen } from "./windowFullScreen";
import { fetchReleases } from "./releaseList";
import { scrubText } from "./reportScrub";
import { enforceSingleInstance, onlyIfFirst } from "./singleInstance";
import { startSession } from "./sessionLock";
import { STALL_DUMP_FILE } from "./stallDump";
import { testHooksEnabled } from "./testHooks";
import { EngineEvidenceWriter } from "./engineEvidenceForTest";
import { IntegrityChecker, settledLibrary } from "./integrityCheck";
import {
  RECOVERY_RELOAD_CHANNEL,
  RECOVERY_REPORT_CHANNEL,
  WINDOW_REOPENED_MESSAGE,
  createRendererRecovery,
  resolveRecoveryPaths,
} from "./rendererRecovery";
import { createRendererWatchdog, type RendererWatchdog } from "./rendererWatchdog";
import { UpdateNotes, openNoteLink, openReleasePage, pruneInstalledUpdates } from "./updateNotes";
import { compareVersions, isTestVersion } from "./updateRule";
import { Backups, RESTORE_TIMEOUT_MS, validBackupName } from "./backups";
import { Updater, type UpdateState, type WindowsInstallTrace, type WindowsUpdater } from "./updater";
import { WATCHER_START_WAIT_MS, makeInstallLog, spawnInstallerWatched, stopLeftovers } from "./windowsInstall";
import {
  E2E_DISPLAY_ENV,
  displayChoice,
  testWindowOptions,
  testWindowPlacement,
} from "./testWindowPlacement";
import { DEFAULT_WINDOW_SIZE, WINDOW_MIN_SIZE, createWindowStateSaver, placeWindow } from "./windowSize";
import { DEFAULT_WINDOW_THEME, applyWindowTheme } from "./windowTheme";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const isDev = process.env.NODE_ENV === "development";
const DEV_URL = process.env.CUEPOINT_RENDERER_URL ?? "http://localhost:5173";

// Windows: the running window joins the installer's taskbar shortcut as one button (V2).
applyAppUserModelId(app);

/**
 * One copy of CuePoint at a time (DIST-06, fact 8), asked for before anything else here
 * can start an engine or a reporter. A second copy quits at once; the first comes forward.
 * The lock is per user-data folder, and every end-to-end run has its own.
 */
const firstInstance = enforceSingleInstance(app, () => BrowserWindow.getAllWindows()[0] ?? null);

/**
 * The marker for an unclean exit (HARDEN-03): looked for, and this session's written, only now
 * that the lock is ours, so a second copy never reads the first's marker as a crash. Removed in
 * the quit's cleanup. Told to the engine at each launch and to the page.
 */
const sessionMarker = startSession({
  folder: app.getPath("userData"),
  first: firstInstance,
  appVersion: app.getVersion(),
});

/**
 * Main's own settings, read when first needed: the user-data folder is the
 * app's to name. One store is shared by the set list folder and the
 * error-reporting choice.
 */
let mainSettings: MainSettingsStore | null = null;

function mainSettingsStore(): MainSettingsStore {
  mainSettings ??= new MainSettingsStore(path.join(app.getPath("userData"), MAIN_SETTINGS_FILE));
  return mainSettings;
}

function setListFolders(): SetListFolderStore {
  return setListFolderStore(mainSettingsStore());
}

/**
 * Which build this is: the release, `dist` and environment every process reports (REPORT-07).
 * Handed to the SDK, to the engine's environment and, through `app:buildInfo`, to the page.
 */
const build = currentBuildInfo(app.isPackaged, app.getVersion());

/**
 * Whether error reports may be sent (REPORT-01, DEC-128). Written to the file
 * first, then told to the engine, which also reads it from its environment at
 * launch.
 */
const errorReporting = new ErrorReportingChoice(mainSettingsStore(), (enabled) =>
  engine.setErrorReporting(enabled),
);

// Read before `app.whenReady()`, so a crash during start-up respects the
// choice (DEC-128). `app.getPath("userData")` is available before ready.
errorReporting.enabled();

// A version whose graphics process kept crashing starts without graphics acceleration, which can
// only be chosen before ready (ELECTRON-G, `gpuFallback.ts`).
/** Told of child processes that went during a launch without acceleration. */
let noteSoftwareLaunchChildGone: ReturnType<typeof createSoftwareLaunchForget> | null = null;
if (startsWithoutAcceleration(mainSettingsStore().read().softwareGraphicsFor, app.getVersion())) {
  app.disableHardwareAcceleration();
  // A launch that ran this long without acceleration or a graphics crash forgets it, so the next
  // one tries the graphics card again.
  noteSoftwareLaunchChildGone = createSoftwareLaunchForget(() => {
    try {
      mainSettingsStore().update({ softwareGraphicsFor: null });
    } catch {
      // Kept: forgotten after a later launch.
    }
  });
}

/** The page's process died at least once this run: its first load failing then is not an error. */
let pageGoneThisRun = false;

/**
 * Main reports its own failures (REPORT-04, DEC-126, DEC-127), set up before
 * anything else here can fail and before `app.whenReady()`, which the SDK needs.
 *
 * Nothing is set up, and nothing is sent, without a DSN: a packaged app has the built-in one
 * (DEC-148), a run from source only what `CUEPOINT_SENTRY_DSN` names (DEC-150), and `off` is none.
 * The choice is read at the time
 * of each event, so turning reporting off takes effect at once. The engine's
 * session token is 48 hex characters, which the scrubber removes by shape, and the
 * engine supervisor also hands it over when it makes one (`processReporter.addToken`).
 */
const reportingOn = setupMainReporting({
  dsn: mainReportingDsn(process.env, app.isPackaged),
  build,
  choice: () => errorReporting.enabled(),
  scrubContext: {
    home: safely(() => app.getPath("home")),
    userName: safely(() => os.userInfo().username),
    appRoots: app.isPackaged
      ? [process.resourcesPath, safely(() => path.dirname(app.getPath("exe")))].filter(
          (root): root is string => typeof root === "string" && root !== "",
        )
      : [],
    tokens: [],
  },
});

// The memory a crash report carries (ELECTRON-8): read at the report, plus the engine's and the
// player's from the last look at the process table. Looked at every few minutes while reporting
// is on and the person allows reports, and when the heartbeat first misses the engine. One look
// at a time, never waited for.
let lookingAtProcesses = false;
function lookAtProcesses(timed = false): void {
  if (timed) {
    const win = mainWindow && !mainWindow.isDestroyed() ? mainWindow : null;
    if (!timedLookWanted(win ? { visible: win.isVisible(), minimized: win.isMinimized() } : null)) return;
  }
  if (!reportingOn || lookingAtProcesses || !errorReporting.enabled()) return;
  lookingAtProcesses = true;
  readProcessTableAsync(PROCESS_LOOK_TIMEOUT_MS)
    .then((table) => noteProcessTable(table, process.pid))
    .catch(() => undefined)
    .finally(() => {
      lookingAtProcesses = false;
    });
}
if (reportingOn) {
  setMemoryContext(() =>
    memoryPicture(app.getAppMetrics(), { totalBytes: os.totalmem(), freeBytes: os.freemem() }),
  );
  setInterval(() => lookAtProcesses(true), PROCESS_LOOK_EVERY_MS).unref();
}

/** `read()`, or null when it throws (a user with no name, a path not yet known). */
function safely(read: () => string): string | null {
  try {
    return read() || null;
  } catch {
    return null;
  }
}

/** What the renderer sends to pick tracks; the engine validates it. */
type FileFindSelection = Parameters<EngineSupervisor["startFileFind"]>[0]["selection"];

/**
 * The engine, told where the player's mpv is so it can analyse audio with it
 * (WAVE-01, DEC-123). The same resolution the player uses, so the two can never
 * disagree about which binary is CuePoint's decoder.
 */
const engine: EngineSupervisor = new EngineSupervisor({
  decoderPath: (): string | null =>
    resolvePlayerBinary({
      packaged: app.isPackaged,
      resourcesPath: process.resourcesPath,
      repoRoot: engine.getRepoRoot(),
    })?.path ?? null,
  // A closure, so `errorReporting` (declared below) is read at launch, not here.
  errorReporting: (): boolean => errorReporting.enabled(),
  build,
  // The last session did not end (HARDEN-03); the engine looks at its library for it.
  uncleanExit: (): boolean => sessionMarker.uncleanExit,
  // The test-only stall route exists only in an end-to-end run (HARDEN-05).
  testHooks: (): boolean => testHooksEnabled(),
  // Where a frozen engine writes its stacks; read when the heartbeat kills it (ELECTRON-3).
  stallFile: (): string | null => {
    try {
      return path.join(app.getPath("logs"), STALL_DUMP_FILE);
    } catch {
      return null;
    }
  },
  // A probe unanswered: the engine's memory is read while it is still there (ELECTRON-8).
  onHeartbeatMissed: (): void => lookAtProcesses(),
  // The engine's exits, restarts and give-ups, once per incident (REPORT-05).
  reporter: processReporter,
  // The window re-reads the status at once on each change, rather than at its next poll: a
  // killed engine can be back before that. No payload; the page asks `getEngineStatus()`.
  onStatusChanged: (): void => {
    if (mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.send("engine:statusChanged");
  },
  // The engine keeps the Beatport sign-in token in memory only: after every start, hand it over
  // again (C12). Not awaited, so the start is not held up by it.
  onStarted: (): void => {
    void beatportAuth()
      .onEngineStarted()
      .catch(() => breadcrumb("beatport", "could not hand the token to the engine"));
  },
});

/** Backups and restore (HARDEN-01b): the restore stops the engine, runs it once, and starts it again. */
const backups = new Backups({
  engine,
  shell,
  join: (folder, name) => path.join(folder, name),
  notify: (event): void => {
    if (mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.send("backups:restoreEvent", event);
  },
});

/** What a person cannot start while a restore holds the library (HARDEN-01b). */
const BLOCKED_DURING_RESTORE = /^(engine:(start|resume|apply)|backups:create$|engine:restart$)/;

/**
 * The Beatport sign-in (C12). Built when first needed, after the app is ready: the sign-in
 * partition and `safeStorage` are not available before that. The token never leaves main; the
 * renderer is told a state and a masked preview only.
 */
let beatportSignIn: BeatportAuth | null = null;
let beatportSignInSession: Electron.Session | null = null;
let beatportSignInLog: BeatportSignInLog | null = null;

function beatportAuth(): BeatportAuth {
  if (beatportSignIn) return beatportSignIn;
  const partition = session.fromPartition(BEATPORT_PARTITION);
  beatportSignInSession = partition;
  const endpoints = beatportEndpoints(process.env, {
    packaged: app.isPackaged,
    e2e: displayChoice(process.env[E2E_DISPLAY_ENV]) !== null,
  });
  // A token-free log of the sign-in, next to cuepoint.log (the engine says where; Electron's own
  // logs folder is the fallback). It is always on: it holds scopes, statuses, hosts and paths only.
  const signInLog = new BeatportSignInLog({
    getLogsDir: async () => (await engine.getLogsDir()).logs_dir,
    fallbackDir: () => app.getPath("logs"),
  });
  beatportSignInLog = signInLog;
  const log = (event: string, fields?: Record<string, string | number | boolean | null | undefined>): void =>
    signInLog.log(event, fields);
  log("start", {
    app: app.getVersion(),
    platform: process.platform,
    arch: process.arch,
    electron: process.versions.electron,
    endpoints: endpoints.extraOrigins.length > 0 ? "e2e" : "beatport",
  });
  beatportSignIn = new BeatportAuth({
    host: new ElectronSignInHost({
      BrowserWindow,
      session: partition,
      parent: () => mainWindow,
      packaged: app.isPackaged,
      endpoints,
      log,
    }),
    store: new BeatportTokenStore(path.join(app.getPath("userData"), BEATPORT_TOKEN_FILE), safeStorage, (message) => breadcrumb("beatport", message)),
    engine: {
      setSession: (token, expiresAt) => engine.setBeatportSessionToken(token, expiresAt),
      takeLegacy: () => engine.takeLegacyBeatportToken(),
      blankLegacy: () => engine.setBeatportToken(""),
    },
    fetch: netFetch,
    apiBase: endpoints.apiBase,
    envTokenSet: () => (process.env.BEATPORT_ACCESS_TOKEN ?? "").trim() !== "",
    isOnline: () => net.isOnline(),
    broadcast: (status) => {
      // Only the main window has the bridge; the sign-in windows have no preload.
      if (mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.send("beatport:authChanged", status);
    },
    // The live token joins what the report scrubber removes.
    onToken: addReportingToken,
    breadcrumb: (message) => breadcrumb("beatport", message),
    log,
  });
  beatportSignIn.init();
  // A computer that slept past the token's end renews on waking (the timer may have been late).
  powerMonitor.on("resume", () => beatportSignIn?.wake());
  powerMonitor.on("unlock-screen", () => beatportSignIn?.wake());
  return beatportSignIn;
}

/** The app's one main window, which the sign-in window is modal to. */
let mainWindow: BrowserWindow | null = null;
/** The main window's own full screen, for the Party view on macOS (windowFullScreen.ts). */
let mainWindowFullScreen: WindowFullScreen | null = null;

/** Tells the window the library's state may have changed (a check failed, a "Try again" settled). */
function libraryStateChanged(): void {
  if (mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.send("library:stateChanged");
}

/**
 * Looks at the library for damage after an unclean exit and once a week (HARDEN-03, DEC-181).
 * Started once the window has shown, never before, and never awaited.
 */
const integrity = new IntegrityChecker({
  engine,
  settings: {
    read: () => mainSettingsStore().read(),
    update: (patch) => mainSettingsStore().update(patch),
  },
  uncleanExit: () => sessionMarker.uncleanExit,
  onChanged: libraryStateChanged,
});
// An unclean exit owes a check even if the app is killed again before the window shows it.
integrity.noteStart();

/**
 * What the end-to-end specs reach from the app handle (`app.evaluate`), only in a run with the test
 * hooks on (`CUEPOINT_E2E`, HARDEN-05): the engine's port and token never leave this process, so
 * the stall is asked from here.
 */
if (testHooksEnabled()) {
  (
    globalThis as {
      __cuepointTest?: { stallEngine: () => Promise<number>; engineDiagnostics: () => EngineDiagnostics };
    }
  ).__cuepointTest = {
    stallEngine: () => engine.stallForTest(),
    engineDiagnostics: () => engine.diagnosticsForTest(),
  };
}

/** Set when the quit begins: a window that goes then is not one to reopen. */
let quitStarted = false;

/**
 * A renderer that stopped (HARDEN-05): reloaded once, with a message the page can show; a second
 * stop within a minute replaces the window with `recovery.html`.
 */
let reopenedNotice: string | null = null;
let recoveryWindow: BrowserWindow | null = null;
const rendererRecovery = createRendererRecovery({
  now: () => Date.now(),
  isQuitting: () => quitStarted,
  reload: (): void => {
    const win = mainWindow;
    if (!win || win.isDestroyed()) return;
    reopenedNotice = WINDOW_REOPENED_MESSAGE;
    win.webContents.once("did-finish-load", () => {
      // The page may not be listening yet; it can also ask (`windowRecovery.take`).
      if (!win.isDestroyed()) win.webContents.send("window:reopened", WINDOW_REOPENED_MESSAGE);
    });
    win.webContents.reload();
  },
  showRecoveryPage: (): void => showRecoveryPage(),
});

/**
 * The main window's page asked on a timer, for the one that is there but wedged: Electron then says
 * neither crashed nor loading, `render-process-gone` never comes, and the window stays blank (seen
 * on a Linux CI run after a forced crash). Its process is ended, and goes the way a crash goes.
 */
let rendererWatchdog: RendererWatchdog | null = null;
function watchRenderer(win: BrowserWindow): void {
  rendererWatchdog?.stop();
  const contents = win.webContents;
  const dog = createRendererWatchdog({
    probe: () => contents.executeJavaScript("1"),
    canProbe: () =>
      !win.isDestroyed() &&
      !quitStarted &&
      !contents.isLoading() &&
      !contents.isCrashed() &&
      !contents.isDevToolsOpened(),
    kill: (): void => {
      const pid = contents.getOSProcessId();
      if (pid > 0 && pid !== process.pid) process.kill(pid, "SIGKILL");
    },
    stopped: (details): void => {
      if (mainWindow === win && !win.isDestroyed()) rendererRecovery.handle(details);
    },
  });
  rendererWatchdog = dog;
  dog.start();
  win.on("closed", () => {
    dog.stop();
    if (rendererWatchdog === dog) rendererWatchdog = null;
  });
}

/** The recovery page: its own small window, with a preload that has two calls, in the place of the stopped one. */
function showRecoveryPage(): void {
  const old = mainWindow;
  const recoveryPaths = resolveRecoveryPaths(__dirname);
  const bounds = old && !old.isDestroyed() ? old.getBounds() : undefined;
  const theme = mainSettingsStore().read().windowTheme ?? DEFAULT_WINDOW_THEME;
  const win = new BrowserWindow({
    ...(bounds ?? { width: DEFAULT_WINDOW_SIZE.width, height: DEFAULT_WINDOW_SIZE.height }),
    ...WINDOW_MIN_SIZE,
    backgroundColor: theme.background,
    autoHideMenuBar: true,
    show: false,
    webPreferences: {
      preload: recoveryPaths.preload,
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  recoveryWindow = win;
  win.on("closed", () => {
    if (recoveryWindow === win) recoveryWindow = null;
    // Closed with no app window behind it: a hidden renewal window must not keep the app open (Y4).
    if (mainWindow === null) beatportSignIn?.dispose();
  });
  win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  win.webContents.on("will-navigate", (event) => event.preventDefault());
  win.once("ready-to-show", () => win.show());
  void win.loadFile(recoveryPaths.page).catch(() => undefined);
  // The stopped window goes after this one is up, so the app never has no window (and quits).
  mainWindow = null;
  if (old && !old.isDestroyed()) old.destroy();
}

/** The recovery page's two calls, from its own window only. */
function registerRecoveryHandlers(): void {
  const fromRecoveryPage = (event: IpcMainInvokeEvent): boolean =>
    recoveryWindow !== null && !recoveryWindow.isDestroyed() && event.sender === recoveryWindow.webContents;
  // A second press while the first window is still opening is ignored (Y4).
  const reloadOnce = singleFlight(async (closing: BrowserWindow | null) => {
    rendererRecovery.reset();
    // The new window first, so the app is never without one; the engine is still running.
    try {
      await createWindow({ startEngine: false });
    } finally {
      if (closing && !closing.isDestroyed()) closing.destroy();
    }
  }, undefined);
  handle(RECOVERY_RELOAD_CHANNEL, (event) => {
    if (!fromRecoveryPage(event)) return false;
    void reloadOnce(recoveryWindow).catch(() => undefined);
    return true;
  });
  handle(RECOVERY_REPORT_CHANNEL, (event) => {
    if (!fromRecoveryPage(event)) return false;
    // Phase 13's report, from main: the page has no app in it to open a dialog. Goes only when
    // the person has reporting on; the answer says whether it did.
    const id = reportUnexpected(new Error("The window stopped twice within a minute."), {
      level: "error",
      tags: { "renderer.recovery": "stopped-twice" },
    });
    return id !== null;
  });
}

/**
 * The audio player (PLAYER-03, DEC-050).
 *
 * Constructed eagerly but started lazily: no mpv process exists until
 * something is played, so a session that never plays a track never pays for
 * one. `packaged` and the paths are passed in rather than read inside, which
 * is what keeps the supervisor testable without an Electron runtime.
 */
const player = new PlayerSupervisor({
  packaged: app.isPackaged,
  resourcesPath: process.resourcesPath,
  repoRoot: engine.getRepoRoot(),
  reporter: processReporter,
});

/**
 * The queue on top of the player (PLAYER-04, DEC-050).
 *
 * Everything the renderer asks for goes through here rather than at the
 * supervisor directly, so the queue and what mpv is doing cannot disagree.
 */
const playback = new PlaybackController(player);

/**
 * macOS gates global media keys behind the Accessibility permission; Windows
 * and Linux gate nothing, and get no permission object at all.
 *
 * `isTrustedAccessibilityClient(false)` asks without prompting, which is what
 * every focus needs. Passing `true` is what opens the system dialog, and that
 * belongs behind `MediaKeyBinding`'s once-per-session guard rather than here.
 */
const mediaKeyPermission =
  process.platform === "darwin"
    ? {
        granted: () => {
          try {
            return systemPreferences.isTrustedAccessibilityClient(false);
          } catch {
            // Not every macOS build exposes it; assume the keys are worth trying.
            return true;
          }
        },
        request: () => {
          try {
            systemPreferences.isTrustedAccessibilityClient(true);
          } catch {
            // The prompt is a courtesy — its absence is not a failure to report.
          }
        },
      }
    : undefined;

/** Set when the keys could not be taken before any renderer was listening. */
let pendingMediaKeyNotice: PlayerNotice | null = null;
let mediaKeyNoticeSent = false;

function reportMediaKeysUnavailable(): void {
  if (mediaKeyNoticeSent) return;
  mediaKeyNoticeSent = true;
  const notice: PlayerNotice = {
    id: Date.now(),
    kind: "media-keys-unavailable",
    message:
      "Your keyboard's media keys will not control CuePoint until you allow it " +
      "under System Settings → Privacy & Security → Accessibility. Everything " +
      "else about playback works without it.",
    count: 0,
    stopped: false,
  };
  if (noticeWatchers.size > 0) pushPlayerNotice(notice);
  // Unlike a track failure, this is *state* rather than an event: it is still
  // true whenever the renderer gets around to listening, so it is held rather
  // than dropped. That is why it does not contradict `noticeWatchers`' refusal
  // to replay — there is nothing stale about a permission that is still missing.
  else pendingMediaKeyNotice = notice;
}

/**
 * The machine's media keys, held only while CuePoint has focus (PLAYER-12).
 *
 * See `mediaKeys.ts` for why they are borrowed rather than taken: they are
 * global to the operating system, and a player that keeps them while it is in
 * the background swallows the keys meant for whatever the user is actually
 * looking at.
 */
const mediaKeys = new MediaKeyBinding(
  globalShortcut,
  {
    playPause: () => playback.togglePause(),
    next: () => playback.next(),
    previous: () => playback.previous(),
  },
  {
    permission: mediaKeyPermission,
    onStateChange: (state) => {
      if (state === "unavailable") reportMediaKeysUnavailable();
    },
  },
);

/**
 * Renderers watching playback state.
 *
 * Refcounted per renderer the way `subscribeJobEvents` is: a window that
 * reloads must not leave a dead sender being pushed to, and two subscribers in
 * one window must not cancel each other.
 */
const playerWatchers = new Map<number, { sender: Electron.WebContents; refs: number }>();
let playerUnsubscribe: (() => void) | null = null;

function pushPlayerState(snapshot: unknown): void {
  for (const [id, watcher] of playerWatchers) {
    if (watcher.sender.isDestroyed()) {
      playerWatchers.delete(id);
      continue;
    }
    watcher.sender.send("player:state", snapshot);
  }
  if (playerWatchers.size === 0 && playerUnsubscribe) {
    playerUnsubscribe();
    playerUnsubscribe = null;
  }
}

/**
 * Renderers watching the loudness meter, refcounted the same way. The supervisor measures and
 * throttles; this only fans each reading out, and stops listening when nobody watches.
 */
const levelWatchers = new Map<number, { sender: Electron.WebContents; refs: number }>();
let levelsUnsubscribe: (() => void) | null = null;

function stopLevelsIfUnwatched(): void {
  if (levelWatchers.size === 0 && levelsUnsubscribe) {
    levelsUnsubscribe();
    levelsUnsubscribe = null;
  }
}

function pushPlayerLevels(reading: unknown): void {
  for (const [id, watcher] of levelWatchers) {
    if (watcher.sender.isDestroyed()) {
      levelWatchers.delete(id);
      continue;
    }
    watcher.sender.send("player:levels", reading);
  }
  stopLevelsIfUnwatched();
}

/**
 * Renderers watching for things to tell the user once (PLAYER-10).
 *
 * A separate subscription from the state stream rather than a field on the
 * snapshot: state is replayed to whoever asks for it, and a notice replayed is
 * a toast about a track that failed ten minutes ago appearing in a window that
 * has just opened.
 */
const noticeWatchers = new Map<number, { sender: Electron.WebContents; refs: number }>();
let noticeUnsubscribe: (() => void) | null = null;

function pushPlayerNotice(notice: unknown): void {
  for (const [id, watcher] of noticeWatchers) {
    if (watcher.sender.isDestroyed()) {
      noticeWatchers.delete(id);
      continue;
    }
    watcher.sender.send("player:notice", notice);
  }
  if (noticeWatchers.size === 0 && noticeUnsubscribe) {
    noticeUnsubscribe();
    noticeUnsubscribe = null;
  }
}

/**
 * The updater (DIST-06) and the notes of the running version (DEC-172). Everything outside
 * the state machine is handed in here: Electron's own network stack, `ditto` and friends,
 * main's settings file and the reporter. Nothing runs until the first window has loaded,
 * and never from source or in an end-to-end run.
 */
const requireFromHere = createRequire(import.meta.url);

/** Runs a program and answers its output; the Mac installer's `ditto`, `plutil` and `lipo`. */
function runProgram(file: string, args: string[]): Promise<string> {
  return new Promise((resolve, reject) => {
    execFile(file, args, { timeout: 5 * 60_000, maxBuffer: 16 * 1024 * 1024 }, (error, stdout) => {
      if (error) reject(error);
      else resolve(stdout);
    });
  });
}

/** Main's own `fetch`, which follows the system's proxy settings and GitHub's redirect to its file host. */
const netFetch = ((input: string | URL | Request, init?: RequestInit) =>
  net.fetch(typeof input === "string" || input instanceof URL ? input.toString() : input.url, init)) as typeof fetch;

const updatesDir = (): string => path.join(app.getPath("userData"), "updates");

/** The Windows install's trace (ELECTRON-F): its log, leftover processes, and the watched installer. */
function windowsInstallTrace(): WindowsInstallTrace {
  const log = makeInstallLog(updatesDir());
  return {
    start: log.start,
    write: log.write,
    stopLeftovers: (note) => {
      stopLeftovers({
        installDir: path.dirname(process.execPath),
        ownExe: process.execPath,
        ownPid: process.pid,
        log: note,
      });
    },
    spawnWatched: (command, args, note, fallback) =>
      spawnInstallerWatched(command, args, { logPath: log.path, log: note, fallback }),
  };
}

const updater = new Updater({
  packaged: app.isPackaged,
  e2e: displayChoice(process.env[E2E_DISPLAY_ENV]) !== null,
  platform: process.platform,
  arch: process.arch,
  translated: process.platform === "darwin" && app.runningUnderARM64Translation,
  appVersion: app.getVersion(),
  env: process.env,
  updatesDir: updatesDir(),
  fetchReleases: (options) => fetchReleases({ ...options, fetchImpl: netFetch }),
  fetchImpl: netFetch,
  // Loaded when first needed, so a Mac or a Linux never loads it; the bundle leaves it external.
  windowsUpdater: () => (requireFromHere("electron-updater") as { autoUpdater: WindowsUpdater }).autoUpdater,
  locateMacBundle: () => locateBundle(app.getPath("exe")),
  pathExists: (target) => fs.existsSync(target),
  readInstallLog: () => {
    // The Mac script's last lines, with the user's name and home folder taken out.
    const text = fs.readFileSync(path.join(updatesDir(), "install.log"), "utf8").trimEnd().split("\n").slice(-20).join("\n");
    return scrubText(text, {
      home: safely(() => app.getPath("home")),
      userName: safely(() => os.userInfo().username),
      appRoots: [],
      tokens: [],
    });
  },
  windowsInstall: process.platform === "win32" ? windowsInstallTrace() : undefined,
  prepareMac: (options) =>
    prepareMacUpdate({
      ...options,
      updatesDir: updatesDir(),
      fetchImpl: netFetch,
      parseYaml: (text) => (requireFromHere("js-yaml") as { load: (text: string) => unknown }).load(text),
      run: runProgram,
      systemVersion: process.getSystemVersion(),
    }),
  installMac: (options) =>
    startInstall({
      ...options,
      updatesDir: updatesDir(),
      spawn,
      // The script's `open` can be replaced only by a test version (DIST-08's staged runs).
      allowOpenOverride: isTestVersion(app.getVersion()),
    }),
  settings: {
    read: () => mainSettingsStore().read(),
    update: (patch) => mainSettingsStore().update(patch),
  },
  report: (key, error, tags) => {
    reportOnce(key, error, { tags });
  },
  quit: () => app.quit(),
});

const updateNotes = new UpdateNotes({
  updatesDir: updatesDir(),
  currentVersion: app.getVersion(),
  settings: {
    read: () => mainSettingsStore().read(),
    update: (patch) => mainSettingsStore().update(patch),
  },
  releases: async () => {
    // Nothing from source or in an end-to-end run goes to the network.
    if (!updater.enabled) return null;
    const result = await fetchReleases({ appVersion: app.getVersion(), fetchImpl: netFetch });
    return result.ok ? result.releases : null;
  },
});

/** The windows listening for the updater's state, counted so each can stop (like the player's). */
const updateWatchers = new Map<number, { sender: Electron.WebContents; refs: number }>();

updater.subscribe((state: UpdateState) => {
  for (const [id, watcher] of updateWatchers) {
    if (watcher.sender.isDestroyed()) {
      updateWatchers.delete(id);
      continue;
    }
    watcher.sender.send("updates:state", state);
  }
});

let privacyExitPrefs = {
  clearCacheOnExit: false,
  clearLogsOnExit: false,
};

/**
 * Open a native dialog, parented to the focused window when there is one.
 *
 * `dialog.showOpenDialog` has two overloads — with a parent window and
 * without — and passing `undefined` as the parent selects neither. The call
 * sites used to write `win ?? undefined`, which works at runtime (Electron
 * ignores a falsy first argument) but does not type-check, and those five
 * errors were the only thing keeping `electron/` out of CI's typecheck.
 *
 * Choosing the overload explicitly keeps the behaviour identical and lets the
 * gate go on.
 */
function showOpenDialogFor(
  win: BrowserWindow | null,
  options: Electron.OpenDialogOptions,
): Promise<Electron.OpenDialogReturnValue> {
  return win ? dialog.showOpenDialog(win, options) : dialog.showOpenDialog(options);
}

function showSaveDialogFor(
  win: BrowserWindow | null,
  options: Electron.SaveDialogOptions,
): Promise<Electron.SaveDialogReturnValue> {
  const asked = win ? dialog.showSaveDialog(win, options) : dialog.showSaveDialog(options);
  // HARDEN-04: the folder a file is saved to is where a killed write leaves a temporary file,
  // so the next start sweeps the last few.
  return asked.then((result) => {
    if (!result.canceled && result.filePath) {
      try {
        mainSettingsStore().rememberExportFolder(path.dirname(result.filePath));
      } catch {
        // A convenience; the save goes on without it.
      }
    }
    return result;
  });
}

/**
 * Every IPC handler goes through here, in one place (REPORT-04): the channel and
 * outcome become a breadcrumb, a handler that throws is reported, and an engine
 * error is rethrown with its status, code and report id (`bridgeError.ts`).
 * `desktopContract.test.ts` reads these calls as it read `ipcMain.handle`.
 */
function handle(
  channel: string,
  handler: (event: IpcMainInvokeEvent, ...args: any[]) => unknown,
): void {
  if (BLOCKED_DURING_RESTORE.test(channel)) {
    const run = handler;
    handler = (event, ...args) => {
      if (backups.isRestoring()) throw new Error("Your library is being restored. Try again in a moment.");
      return run(event, ...args);
    };
  }
  if (testHooksEnabled()) {
    const run = handler;
    handler = async (event, ...args) => {
      try {
        return await run(event, ...args);
      } catch (error) {
        engineEvidence.note(channel, error);
        throw error;
      }
    };
  }
  ipcMain.handle(channel, wrapIpcHandler(channel, handler));
}

/** End-to-end runs only: what main sees when a call cannot reach the engine (`engineEvidenceForTest.ts`). */
const engineEvidence = new EngineEvidenceWriter({ diagnostics: () => engine.diagnosticsForTest() });

/**
 * What a Statistics call may carry (STATS-04): nothing, or an object whose `limit` is a finite
 * whole number and whose `since`, `tz`, `sinceRead` and `scope` are text. Only those five keys go
 * on; anything else the renderer sent is dropped, and the engine judges the values.
 */
function statisticsParams(raw: unknown): StatisticsPlaysParams | undefined {
  if (raw == null) return undefined;
  if (typeof raw !== "object" || Array.isArray(raw)) {
    throw new Error("Statistics needs an object of options");
  }
  const given = raw as Record<string, unknown>;
  const out: StatisticsPlaysParams = {};
  if (given.limit != null) {
    if (typeof given.limit !== "number" || !Number.isInteger(given.limit)) {
      throw new Error("Statistics option limit must be a whole number");
    }
    // The engine accepts only the five lengths; it refuses any other.
    out.limit = given.limit as StatisticsPlaysParams["limit"];
  }
  for (const key of ["since", "tz", "sinceRead", "scope"] as const) {
    const value = given[key];
    if (value == null) continue;
    if (typeof value !== "string") throw new Error(`Statistics option ${key} must be text`);
    out[key] = value;
  }
  return out;
}

/** CuePoint's one menu bar (FLW-20); set up when the app is ready, rebuilt when the size changes. */
let appMenu: ReturnType<typeof installAppMenu> | null = null;

function registerIpcHandlers(): void {
  // A page was drawn (fire and forget); the page name and time are checked in `pageSwitchLog`.
  ipcMain.on("app:pageSwitch", (_event, page: unknown, drawMs: unknown) => {
    pageSwitchLog?.report(page, drawMs);
  });
  // The computer's locale, answered at once (the page asks while it writes its first date): dates
  // follow the region set in the system rather than Chromium's language (M498).
  ipcMain.on("app:systemLocale", (event) => {
    event.returnValue = safely(() => app.getSystemLocale()) ?? null;
  });
  // The renderer's sizes and the current one, for View → Size (FLW-20).
  handle("menu:setSizeState", (_event, state: unknown) => {
    appMenu?.setSizeState(state);
  });
  // Which panels are open, for the check marks in View (M497).
  handle("menu:setViewState", (_event, state: unknown) => {
    appMenu?.setViewState(state);
  });
  // The app theme's background and light or dark: the window's own colour, and the system theme the
  // title bar and the native menu follow (M492, M495, M496). Remembered for the next launch.
  // The window's own full screen, from the main window's page only (the Party view on macOS).
  handle("window:setFullScreen", (event, on: unknown) => {
    if (typeof on !== "boolean" || !mainWindow || mainWindow.isDestroyed() || event.sender !== mainWindow.webContents) return false;
    mainWindowFullScreen?.set(on);
    return true;
  });
  handle("window:setTheme", (_event, theme: unknown) =>
    applyWindowTheme(
      {
        nativeTheme,
        window: () => mainWindow,
        remember: (value) => mainSettingsStore().update({ windowTheme: value }),
      },
      theme,
    ),
  );
  handle("engine:status", () => engine.getStatus());
  handle("engine:restart", () => engine.restart());
  handle("engine:searchLibrary", (_event, params) => engine.searchLibrary(params));
  handle("engine:browseLibrary", (_event, params) => engine.browseLibrary(params));
  handle("engine:getLibraryPlaylists", () => engine.getLibraryPlaylists());
  handle("engine:getLibraryFacet", (_event, params) =>
    engine.getLibraryFacet(params),
  );
  handle("engine:getLibraryQuickFacets", (_event, params) =>
    engine.getLibraryQuickFacets(params),
  );
  handle("engine:getCompatibleKeys", (_event, params) => engine.getCompatibleKeys(params));
  handle("engine:getKeysPopulation", (_event, params) => engine.getKeysPopulation(params));
  handle("engine:getLibraryFilterFields", () => engine.getLibraryFilterFields());
  handle("engine:getLibraryTrack", (_event, params) =>
    engine.getLibraryTrack(params),
  );
  // CLEAN-09: a thumbnail crosses as bytes. The preload turns them into an
  // object URL, so no path and no original image reaches the renderer.
  handle("engine:getTrackArtwork", (_event, params) =>
    engine.getTrackArtwork(params),
  );

  // CuePoint's own organization (ORG-08). Every one of these is a thin
  // forward: the main process supervises and bridges, and every rule
  // about what a Collection may hold or what a rating may be lives in
  // Python.
  handle("engine:getCollections", () => engine.getCollections());
  handle("engine:getCollectionEntries", (_event, params) =>
    engine.getCollectionEntries(params),
  );
  handle("engine:createCollection", (_event, params) =>
    engine.createCollection(params),
  );
  handle("engine:createCollectionFrom", (_event, params) =>
    engine.createCollectionFrom(params),
  );
  handle("engine:renameCollection", (_event, params) =>
    engine.renameCollection(params),
  );
  handle("engine:moveCollection", (_event, params) =>
    engine.moveCollection(params),
  );
  handle("engine:deleteCollection", (_event, params) =>
    engine.deleteCollection(params),
  );
  handle("engine:previewCollectionDelete", (_event, params) =>
    engine.previewCollectionDelete(params),
  );
  handle("engine:addTracksToCollection", (_event, params) =>
    engine.addTracksToCollection(params),
  );
  handle("engine:insertTrackInCollection", (_event, params) =>
    engine.insertTrackInCollection(params),
  );
  handle("engine:removeCollectionEntries", (_event, params) =>
    engine.removeCollectionEntries(params),
  );
  handle("engine:reorderCollectionEntry", (_event, params) =>
    engine.reorderCollectionEntry(params),
  );
  handle("engine:saveSmartCollection", (_event, params) =>
    engine.saveSmartCollection(params),
  );
  handle("engine:updateSmartCollection", (_event, params) =>
    engine.updateSmartCollection(params),
  );
  handle("engine:duplicateSmartCollection", (_event, params) =>
    engine.duplicateSmartCollection(params),
  );
  handle("engine:freezeSmartCollection", (_event, params) =>
    engine.freezeSmartCollection(params),
  );
  handle("engine:getTags", () => engine.getTags());
  handle("engine:createTag", (_event, params) =>
    engine.createTag(params),
  );
  handle("engine:updateTag", (_event, params) =>
    engine.updateTag(params),
  );
  handle("engine:deleteTag", (_event, params) =>
    engine.deleteTag(params),
  );
  handle("engine:mergeTags", (_event, params) =>
    engine.mergeTags(params),
  );
  handle("engine:assignTag", (_event, params) =>
    engine.assignTag(params),
  );
  handle("engine:unassignTag", (_event, params) =>
    engine.unassignTag(params),
  );
  handle("engine:setTrackMetadata", (_event, params) =>
    engine.setTrackMetadata(params),
  );
  handle("engine:getTrackHistory", (_event, params) =>
    engine.getTrackHistory(params),
  );
  handle("engine:applyBatch", (_event, params) =>
    engine.applyBatch(params),
  );

  // Clean (CLEAN-11). Thin forwards, as ORG-08's are: what a match state, a
  // hand edit or a tag write may be is decided in Python.
  handle("engine:startCleanMatch", (_event, params) =>
    engine.startCleanMatch(params),
  );
  handle("engine:resumeCleanMatch", (_event, params) =>
    engine.resumeCleanMatch(params),
  );
  handle("engine:getResumableMatches", () => engine.getResumableMatches());
  handle("engine:getTrackMatches", (_event, params) =>
    engine.getTrackMatches(params),
  );
  handle("engine:getMatchCandidates", (_event, params) =>
    engine.getMatchCandidates(params),
  );
  // CLEAN-12: the renderer names a track, never a path.
  handle("engine:getTrackFolder", (_event, params) =>
    engine.getTrackFolder(params),
  );
  handle("engine:decideMatch", (_event, params) =>
    engine.decideMatch(params),
  );
  handle("engine:correctMatch", (_event, params) =>
    engine.correctMatch(params),
  );
  handle("engine:correctMatches", (_event, params) =>
    engine.correctMatches(params),
  );
  handle("engine:getMatchJobs", (_event, params) =>
    engine.getMatchJobs(params),
  );
  handle("engine:deleteMatchJobs", (_event, params) =>
    engine.deleteMatchJobs(params),
  );
  handle("engine:getMatchReview", (_event, params) =>
    engine.getMatchReview(params),
  );
  handle("engine:setMatchTicks", (_event, params) =>
    engine.setMatchTicks(params),
  );
  handle("engine:getCandidateArtwork", (_event, params) =>
    engine.getCandidateArtwork(params),
  );
  handle("engine:getCandidatePreview", (_event, params) =>
    engine.getCandidatePreview(params),
  );
  handle("engine:getCatalogPreview", (_event, params) =>
    engine.getCatalogPreview(params),
  );
  handle("engine:applyMatch", (_event, params) =>
    engine.applyMatch(params),
  );
  handle("engine:previewApplyMatch", (_event, params) =>
    engine.previewApplyMatch(params),
  );
  handle("engine:setTrackOverrides", (_event, params) =>
    engine.setTrackOverrides(params),
  );
  handle("engine:revertChange", (_event, params) =>
    engine.revertChange(params),
  );
  handle("engine:searchMatch", (_event, params) =>
    engine.searchMatch(params),
  );
  handle("engine:revertBatch", (_event, params) =>
    engine.revertBatch(params),
  );
  handle("engine:startFileCheck", (_event, params) =>
    engine.startFileCheck(params),
  );
  // Find in a folder (DEC-073): the renderer sends only the selection. The folder comes from the
  // native picker opened here, so the renderer never names a path.
  handle("engine:startFileFind", async (_event, params: { selection: FileFindSelection }) => {
    const win = BrowserWindow.getFocusedWindow();
    const pick = await showOpenDialogFor(win, {
      properties: ["openDirectory"],
      title: "Choose a folder to look in",
    });
    if (pick.canceled || pick.filePaths.length === 0) {
      return { canceled: true as const };
    }
    const folder = pick.filePaths[0];
    const started = await engine.startFileFind({ folder, selection: params?.selection });
    return { canceled: false as const, ...started, folder };
  });
  handle("engine:startDuplicateScan", (_event, params) =>
    engine.startDuplicateScan(params),
  );
  handle("engine:getDuplicateGroups", (_event, params) =>
    engine.getDuplicateGroups(params),
  );
  handle("engine:dismissDuplicateGroup", (_event, params) =>
    engine.dismissDuplicateGroup(params),
  );
  handle("engine:keepDuplicateTrack", (_event, params) =>
    engine.keepDuplicateTrack(params),
  );
  handle("engine:getLibraryPending", () => engine.getLibraryPending());
  handle("engine:restoreDuplicateGroup", (_event, params) =>
    engine.restoreDuplicateGroup(params),
  );
  handle("engine:startArtworkScan", (_event, params) =>
    engine.startArtworkScan(params),
  );
  // HARDEN-04: the player lets go of a file a tag write is about to replace, and takes it back.
  const tagRelease = new TagWriteRelease({
    playback,
    jobState: async (jobId) => String((await engine.getJob(jobId)).state ?? ""),
    jobFiles: (jobId) => engine.getTagWrites({ jobId, limit: RESTORE_FILES_LIMIT }),
    report: (message, error) => breadcrumb("tags", `${message}: ${String(error)}`),
  });
  handle("engine:previewTagWrite", async (_event, params) =>
    tagRelease.notePreview(await engine.previewTagWrite(params)),
  );
  handle("engine:startTagWrite", (_event, params) =>
    tagRelease.startFromPreview(params.preview_id, () => engine.startTagWrite(params)),
  );
  handle("engine:countTagPreview", (_event, params) =>
    engine.countTagPreview(params),
  );
  handle("engine:previewSync", async (_event, params) =>
    tagRelease.notePreview(await engine.previewSync(params)),
  );
  handle("engine:startSync", (_event, params) =>
    tagRelease.startFromPreview(params.preview_id, () => engine.startSync(params)),
  );
  handle("engine:getCleanPlaylists", () => engine.getCleanPlaylists());
  handle("engine:startTagRestore", (_event, params) =>
    tagRelease.startRestore(params.job_id, () => engine.startTagRestore(params)),
  );
  handle("engine:getTagWrites", (_event, params) =>
    engine.getTagWrites(params),
  );
  handle("engine:getLibraryHealth", () => engine.getLibraryHealth());
  // Statistics (STATS-04): the engine validates every value; main checks only the shape.
  handle("engine:getStatisticsPlays", (_event, params) =>
    engine.getStatisticsPlays(statisticsParams(params)),
  );
  handle("engine:getStatisticsSpreads", (_event, params) =>
    engine.getStatisticsSpreads(statisticsParams(params)),
  );
  handle("engine:getStatisticsHealth", (_event, params) =>
    engine.getStatisticsHealth(statisticsParams(params)),
  );
  handle("engine:exportReviewList", (_event, params) =>
    engine.exportReviewList(params),
  );
  handle("engine:previewRekordboxExport", (_event, params) =>
    engine.previewRekordboxExport(params),
  );
  handle("engine:startRekordboxExport", (_event, params) =>
    engine.startRekordboxExport(params),
  );
  handle("engine:getRekordboxExportHistory", (_event, params) =>
    engine.getRekordboxExportHistory(params),
  );
  // Discover (DISCOVER-09).
  handle("engine:getDiscoverOptions", () => engine.getDiscoverOptions());
  handle("engine:listDiscoveryRuns", (_event, params) =>
    engine.listDiscoveryRuns(params),
  );
  handle("engine:getDiscoveryRun", (_event, params) =>
    engine.getDiscoveryRun(params),
  );
  handle("engine:getDiscoveryRunTracks", (_event, params) =>
    engine.getDiscoveryRunTracks(params),
  );
  handle("engine:getDiscoveryRunGroups", (_event, params) =>
    engine.getDiscoveryRunGroups(params),
  );
  handle("engine:getDiscoveryGroupTracks", (_event, params) =>
    engine.getDiscoveryGroupTracks(params),
  );
  handle("engine:getDiscoveryGroupSummary", (_event, params) =>
    engine.getDiscoveryGroupSummary(params),
  );
  handle("engine:getDiscoveryGroupArt", (_event, params) =>
    engine.getDiscoveryGroupArt(params),
  );
  handle("engine:getDiscoveryTrackArt", (_event, params) =>
    engine.getDiscoveryTrackArt(params),
  );
  handle("engine:getDiscoveryEntityArt", (_event, params) =>
    engine.getDiscoveryEntityArt(params),
  );
  handle("engine:getBeatportPlaylists", () => engine.getBeatportPlaylists());
  handle("engine:startDiscoveryRun", (_event, params) =>
    engine.startDiscoveryRun(params),
  );
  handle("engine:continueDiscoveryRun", (_event, params) =>
    engine.continueDiscoveryRun(params),
  );
  handle("engine:deleteDiscoveryRun", (_event, params) =>
    engine.deleteDiscoveryRun(params),
  );
  handle("engine:getWantlist", (_event, params) =>
    engine.getWantlist(params),
  );
  handle("engine:addToWantlist", (_event, params) =>
    engine.addToWantlist(params),
  );
  handle("engine:removeFromWantlist", (_event, params) =>
    engine.removeFromWantlist(params),
  );
  handle("engine:setWantlistNote", (_event, params) =>
    engine.setWantlistNote(params),
  );
  handle("engine:setWantlistBought", (_event, params) =>
    engine.setWantlistBought(params),
  );
  handle("engine:startBeatportPlaylistPush", (_event, params) =>
    engine.startBeatportPlaylistPush(params),
  );
  handle("engine:startBeatportResolve", () => engine.startBeatportResolve());
  handle("engine:getDiscoverLists", (_event, params) =>
    engine.getDiscoverLists(params),
  );
  handle("engine:createDiscoverList", (_event, params) =>
    engine.createDiscoverList(params),
  );
  handle("engine:updateDiscoverList", (_event, params) =>
    engine.updateDiscoverList(params),
  );
  handle("engine:deleteDiscoverList", (_event, params) =>
    engine.deleteDiscoverList(params),
  );
  handle("engine:getFollows", (_event, params) => engine.getFollows(params));
  handle("engine:searchFollows", (_event, params) => engine.searchFollows(params));
  handle("engine:getFollowSuggestions", (_event, params) =>
    engine.getFollowSuggestions(params),
  );
  handle("engine:getFollowFeed", (_event, params) => engine.getFollowFeed(params));
  handle("engine:addFollow", (_event, params) => engine.addFollow(params));
  handle("engine:removeFollow", (_event, params) => engine.removeFollow(params));
  handle("engine:markFollowsSeen", (_event, params) => engine.markFollowsSeen(params));
  handle("engine:startFollowsCheck", (_event, params) => engine.startFollowsCheck(params));
  handle("engine:getEntityPage", (_event, params) =>
    engine.getEntityPage(params),
  );
  handle("engine:getEntityBeatport", (_event, params) =>
    engine.getEntityBeatport(params),
  );
  handle("engine:getSimilarTracks", (_event, params) =>
    engine.getSimilarTracks(params),
  );
  // A Set (PREP-08): every answer is { value, refusal }. A saved set list's
  // folder is where the next set list dialog opens.
  handle("engine:getSetPlan", (_event, params) =>
    engine.getSetPlan(params),
  );
  handle("engine:getSetEntries", (_event, params) =>
    engine.getSetEntries(params),
  );
  handle("engine:getSetAnalysis", (_event, params) =>
    engine.getSetAnalysis(params),
  );
  handle("engine:getSetSuggestions", (_event, params) =>
    engine.getSetSuggestions(params),
  );
  handle("engine:getSetListText", (_event, params) =>
    engine.getSetListText(params),
  );
  handle("engine:createSet", (_event, params) =>
    engine.createSet(params),
  );
  handle("engine:createSetFrom", (_event, params) =>
    engine.createSetFrom(params),
  );
  handle("engine:duplicateSet", (_event, params) =>
    engine.duplicateSet(params),
  );
  handle("engine:setSetNotes", (_event, params) =>
    engine.setSetNotes(params),
  );
  handle("engine:createSetChapter", (_event, params) =>
    engine.createSetChapter(params),
  );
  handle("engine:updateSetChapter", (_event, params) =>
    engine.updateSetChapter(params),
  );
  handle("engine:moveSetChapter", (_event, params) =>
    engine.moveSetChapter(params),
  );
  handle("engine:deleteSetChapter", (_event, params) =>
    engine.deleteSetChapter(params),
  );
  handle("engine:splitSetChapter", (_event, params) =>
    engine.splitSetChapter(params),
  );
  handle("engine:moveSetEntry", (_event, params) =>
    engine.moveSetEntry(params),
  );
  handle("engine:setSetEntryTimes", (_event, params) =>
    engine.setSetEntryTimes(params),
  );
  handle("engine:setSetEntryNote", (_event, params) =>
    engine.setSetEntryNote(params),
  );
  handle("engine:acknowledgeSetWarning", (_event, params) =>
    engine.acknowledgeSetWarning(params),
  );
  handle("engine:unacknowledgeSetWarning", (_event, params) =>
    engine.unacknowledgeSetWarning(params),
  );
  handle("engine:saveSetList", (_event, params) =>
    rememberSetListFolder(engine.saveSetList(params), setListFolders()),
  );
  // The waveform analysis (WAVE-03): each answers { value, refusal }.
  handle("engine:getWaveformAnalysis", () => engine.getWaveformAnalysis());
  handle("engine:pauseWaveformAnalysis", () => engine.pauseWaveformAnalysis());
  handle("engine:resumeWaveformAnalysis", () => engine.resumeWaveformAnalysis());
  // The waveforms themselves (WAVE-05); the engine validates every parameter.
  handle("engine:getWaveforms", (_event, params) => engine.getWaveforms(params));
  handle("engine:requestWaveforms", (_event, params) => engine.requestWaveforms(params));
  handle("engine:getWaveformDetail", (_event, params) => engine.getWaveformDetail(params));
  handle("engine:requestWaveformDetail", (_event, params) => engine.requestWaveformDetail(params));
  handle("engine:deleteWaveformData", () => engine.deleteWaveformData());
  handle("engine:startLibraryImport", (_event, params) =>
    engine.startLibraryImport(params),
  );
  handle("engine:startLibraryRefreshPreview", (_event, params) =>
    engine.startLibraryRefreshPreview(params),
  );
  handle("engine:startLibraryRefreshApply", (_event, params) =>
    engine.startLibraryRefreshApply(params),
  );
  handle("engine:getLibrarySummary", () => engine.getLibrarySummary());
  handle("engine:listJobs", async (_event, params) => {
    const answer = await engine.listJobs(params);
    // What was running, for a crash report's memory context (ELECTRON-8).
    noteJobs(answer);
    return answer;
  });
  handle("engine:getRecentActivity", (_event, params) =>
    engine.getRecentActivity(params),
  );
  handle("engine:getJob", (_event, jobId: string) => engine.getJob(jobId));
  handle("engine:getJobResults", (_event, jobId: string) => engine.getJobResults(jobId));
  handle("engine:cancelJob", (_event, jobId: string) => engine.cancelJob(jobId));
  // Backups (HARDEN-01b). Asking first while work runs is the page's job; `restore` answers
  // WORK_RUNNING with what runs, and cancels it itself only when told to.
  // The library's state as the engine worked it out (HARDEN-03). `uncleanExit` is main's own
  // answer, so it is right even when the engine could not be asked.
  handle("library:getState", async () => ({
    ...(await engine.getLibraryStatus()),
    uncleanExit: sessionMarker.uncleanExit,
  }));
  handle("library:getUncleanExit", () => sessionMarker.uncleanExit);
  handle("library:recheck", async () => {
    await engine.recheckLibrary();
    // Answered at once (the engine works on a thread); the page is told when it has settled.
    void settledLibrary(engine).then(libraryStateChanged, () => undefined);
  });
  // What the window was told when it was reopened after a crash, once (HARDEN-05).
  handle("windowRecovery:take", () => {
    const notice = reopenedNotice;
    reopenedNotice = null;
    return notice;
  });
  handle("backups:list", () => backups.listBackups());
  handle("backups:create", () => backups.createBackup());
  handle("backups:restore", (_event, name: unknown, options: unknown) => {
    if (!validBackupName(name)) throw new Error("Choose a backup to restore.");
    const cancelRunning = (options as { cancelRunning?: unknown } | null | undefined)?.cancelRunning === true;
    return backups.restore(name, { cancelRunning });
  });
  handle("backups:showInFolder", (_event, name: unknown) => {
    if (name !== undefined && name !== null && !validBackupName(name)) throw new Error("Choose a backup to show.");
    return backups.showInFolder(name ?? undefined);
  });
  handle("engine:getBeatportTokenStatus", () => engine.getBeatportTokenStatus());
  handle("engine:setBeatportToken", (_event, token: string) => engine.setBeatportToken(token));
  handle("engine:testBeatportToken", (_event, body) => engine.testBeatportToken(body));
  // The Beatport sign-in (C12). Each answers a state and a masked preview, never the token.
  handle("beatport:signIn", () => beatportAuth().signIn());
  handle("beatport:signOut", () => beatportAuth().signOut());
  handle("beatport:getAuth", () => beatportAuth().status());
  handle("beatport:savePastedToken", (_event, token: unknown) => beatportAuth().savePastedToken(token));
  handle("engine:getLogsDir", () => engine.getLogsDir());
  handle("engine:getCuepointLog", (_event, body) => engine.getCuepointLog(body));
  handle("engine:clearCuepointLogs", () => engine.clearCuepointLogs());
  handle("engine:clearCuepointCache", () => engine.clearCuepointCache());
  handle("privacy:setExitPrefs", (_event, prefs: { clearCacheOnExit?: boolean; clearLogsOnExit?: boolean }) => {
    privacyExitPrefs = {
      clearCacheOnExit: Boolean(prefs?.clearCacheOnExit),
      clearLogsOnExit: Boolean(prefs?.clearLogsOnExit),
    };
    return { ok: true as const };
  });
  // `configured` is whether the renderer's reporter has anywhere to send to: main set the SDK up.
  // The app's version and build, for the About dialog (REPORT-07). Nothing in it is secret.
  handle("app:buildInfo", () => build);
  handle("errorReporting:get", () => ({ enabled: errorReporting.enabled(), configured: reportingOn }));
  // End-to-end runs only (they set the display variable): the page may be made to throw.
  handle("testHooks:enabled", () => displayChoice(process.env[E2E_DISPLAY_ENV]) !== null);
  handle("errorReporting:set", (_event, enabled: unknown) => {
    if (typeof enabled !== "boolean") throw new Error("errorReporting:set needs true or false");
    return errorReporting.set(enabled);
  });
  handle(
    "support:exportBundle",
    async (_event, options: { include_logs?: boolean; include_config?: boolean; sanitize?: boolean }) => {
      const win = BrowserWindow.getFocusedWindow();
      const pick = await showOpenDialogFor(win, {
        properties: ["openDirectory", "createDirectory"],
        title: "Choose a folder for the help file",
      });
      if (pick.canceled || pick.filePaths.length === 0) {
        return { canceled: true as const };
      }
      const payload = await engine.exportSupportBundle({
        output_dir: pick.filePaths[0],
        include_logs: options?.include_logs ?? true,
        include_config: options?.include_config ?? true,
        sanitize: options?.sanitize ?? true,
      });
      return { canceled: false as const, ...payload };
    },
  );
  handle("shell:showItemInFolder", (_event, filePath: unknown) => {
    // An absolute file path only (a network share included); a URL or a relative path is ignored.
    const local = revealablePath(filePath);
    if (local !== null) shell.showItemInFolder(local);
  });
  /**
   * "Show found file" (DEC-073): the renderer names a find job and a track, never a path. The
   * path is read here from that job's result, which the engine made, so the renderer cannot
   * reveal anything the find did not locate. Answers whether a file was shown.
   */
  handle("shell:showFoundFile", async (_event, jobId: unknown, trackId: unknown) => {
    if (typeof jobId !== "string" || jobId === "") return false;
    const path = foundFilePath(await engine.getJobResults(jobId), trackId);
    if (path === null) return false;
    shell.showItemInFolder(path);
    return true;
  });
  /**
   * "Open on Beatport" (DISCOVER-10): a Beatport page in the system browser.
   * Anything that is not an https page on Beatport's website is refused here,
   * whatever the renderer sent, and the answer says whether it opened.
   */
  handle("shell:openBeatportPage", async (_event, url: unknown) => {
    const page = beatportPageUrl(url);
    if (page === null) return false;
    await shell.openExternal(page);
    return true;
  });

  // --- The updater (DIST-06) ------------------------------------------------
  // The page reads the state, asks for a check or a restart and hears the changes. It never
  // names an address: the release pages opened here are main's own, from the state or the
  // running version's notes, and only GitHub's CuePoint releases (`openReleasePage`).
  handle("updates:getState", () => updater.getState());
  handle("updates:check", () => updater.check());
  handle("updates:restart", () => updater.restart());
  handle("updates:getWhatsNew", () => updateNotes.getWhatsNew());
  handle("updates:dismissWhatsNew", () => {
    updateNotes.dismissWhatsNew();
  });
  handle("updates:getNotes", () => updateNotes.getNotes());
  // "installer": after an install that did not take, that version's installer for this computer
  // (a GitHub download under the same releases prefix), else its release page (ELECTRON-F).
  handle("updates:openReleasePage", async (_event, which: unknown) => {
    if (which === "current" && !updater.enabled) return false;
    const address =
      which === "current"
        ? (await updateNotes.getNotes()).releaseUrl
        : which === "installer"
          ? (updater.installerUrl() ?? updater.getState().releaseUrl)
          : updater.getState().releaseUrl;
    return openReleasePage(address, shell);
  });
  // A link in a release's notes, which are untrusted text: only GitHub and CuePoint's own site.
  handle("updates:openLink", (_event, url: unknown) => openNoteLink(url, shell));
  handle("updates:subscribe", (event) => {
    const id = event.sender.id;
    const existing = updateWatchers.get(id);
    if (existing) {
      existing.refs += 1;
    } else {
      updateWatchers.set(id, { sender: event.sender, refs: 1 });
      event.sender.once("destroyed", () => updateWatchers.delete(id));
    }
    // Answer at once, so a subscriber is not blind until the next change.
    event.sender.send("updates:state", updater.getState());
    return { ok: true };
  });
  handle("updates:unsubscribe", (event) => {
    const id = event.sender.id;
    const existing = updateWatchers.get(id);
    if (!existing) return { ok: true };
    existing.refs -= 1;
    if (existing.refs <= 0) updateWatchers.delete(id);
    return { ok: true };
  });

  // --- Player (PLAYER-03) ---------------------------------------------------
  // Transport only. There is no queue here: what plays next is PLAYER-04's,
  // which is why there is no `player:next` yet — an endpoint that cannot do
  // anything is worse than an absent one.
  handle("player:getState", () => playback.snapshot());
  /**
   * Whether the media keys are actually working (PLAYER-12, macOS pass row 8).
   *
   * A missing Accessibility permission is durable state, not an event: it is
   * still true an hour after the toast that announced it has faded. Queryable
   * so a screen can say so plainly, and so the E2E suite can assert it without
   * racing a toast that appears during startup.
   */
  handle("player:mediaKeyStatus", () => mediaKeys.status);
  /**
   * Play a view's worth of tracks (DEC-012). There is no single-file `play`:
   * everything that plays goes through the queue, so the two cannot disagree
   * about what is playing.
   */
  handle(
    "player:playQueue",
    async (_event, items: QueueItemInput[], startIndex: number) => {
      // Overtakes a whole-view lookup still running (Q3).
      playRequests.take();
      try {
        await playback.playQueue(items ?? [], startIndex ?? 0);
        return { ok: true as const };
      } catch (error) {
        // A structured result, not a thrown string: "there is no audio player"
        // is something the UI shows a person, not a stack trace.
        return {
          ok: false as const,
          code: (error as { code?: string }).code ?? "player-error",
          error: (error as Error).message,
        };
      }
    },
  );
  /**
   * Play a whole view (PLAYER-05, DEC-012).
   *
   * The renderer sends the query it is showing, not the rows: with DEC-040's
   * windowed table it only holds a hundred of them, and the queue has to be
   * the whole view in the view's own order. Resolving here also keeps up to
   * fifty thousand rows from crossing IPC twice for a list the renderer never
   * needs to see.
   */
  handle(
    "player:playView",
    async (_event, view: LibraryBrowseParams, startIndex: number) => {
      const ticket = playRequests.take();
      try {
        const resolved = await resolveQueueFromView(
          (params) => engine.browseLibrary(params),
          view ?? {},
        );
        // A newer Play was asked for while this view was being looked up: it wins (Q3).
        if (!playRequests.isCurrent(ticket)) {
          return { ok: true as const, queued: 0, total: resolved.total, truncated: false, message: null };
        }
        if (resolved.items.length === 0) {
          return { ok: false as const, code: "empty-view", error: "Nothing to play." };
        }
        await playback.playQueue(resolved.items, startIndex ?? 0);
        return {
          ok: true as const,
          queued: resolved.items.length,
          total: resolved.total,
          truncated: resolved.truncated,
          // Null unless something was actually left out, so the renderer shows
          // a message only when there is one to show.
          message: queueTruncationMessage(resolved),
        };
      } catch (error) {
        // Overtaken meanwhile: its failure says nothing about the Play that won (Q3).
        if (!playRequests.isCurrent(ticket)) {
          return { ok: true as const, queued: 0, total: 0, truncated: false, message: null };
        }
        return {
          ok: false as const,
          code: (error as { code?: string }).code ?? "player-error",
          error: (error as Error).message,
        };
      }
    },
  );
  /**
   * One page of the queue (PLAYER-08).
   *
   * The pushed snapshot carries the queue's shape, not its contents: at
   * PLAYER-05's 50,000-track cap those are ~14.5 MB, and pushing them at the
   * transport's rate is ~58 MB/s of IPC for a panel showing twenty rows.
   */
  handle("player:queueWindow", (_event, offset: number, limit: number) =>
    playback.queueWindow(offset ?? 0, limit ?? 100),
  );
  handle("player:playNext", (_event, items: QueueItemInput[]) =>
    playback.playNextItems(items ?? []),
  );
  handle("player:addToQueue", (_event, items: QueueItemInput[]) =>
    playback.addToQueue(items ?? []),
  );
  handle("player:next", () => playback.next());
  handle("player:previous", () => playback.previous());
  handle("player:jumpTo", (_event, index: number) => playback.jumpTo(index));
  handle("player:removeFromQueue", (_event, id: string) =>
    playback.removeFromQueue(id),
  );
  handle("player:moveInQueue", (_event, from: number, to: number) =>
    playback.moveInQueue(from, to),
  );
  handle("player:clearQueue", () => playback.clearQueue());
  handle("player:setShuffle", (_event, on: boolean) => playback.setShuffle(on));
  handle("player:setRepeat", (_event, mode: RepeatMode) => playback.setRepeat(mode));
  handle("player:pause", () => playback.pause());
  handle("player:resume", () => playback.resume());
  handle("player:toggle", () => playback.togglePause());
  handle("player:stop", () => playback.stop());
  handle("player:seek", (_event, seconds: number) => playback.seek(seconds));
  handle("player:setVolume", (_event, volume: number) => playback.setVolume(volume));
  handle("player:setMuted", (_event, muted: boolean) => playback.setMuted(muted));
  handle("player:subscribeState", (event) => {
    const id = event.sender.id;
    const existing = playerWatchers.get(id);
    if (existing) {
      existing.refs += 1;
    } else {
      playerWatchers.set(id, { sender: event.sender, refs: 1 });
      event.sender.once("destroyed", () => playerWatchers.delete(id));
    }
    playerUnsubscribe ??= playback.onSnapshot(pushPlayerState);
    // Answer immediately so a subscriber is not blind until the next change.
    event.sender.send("player:state", playback.snapshot());
    return { ok: true };
  });
  handle("player:subscribeLevels", (event) => {
    const id = event.sender.id;
    const existing = levelWatchers.get(id);
    if (existing) {
      existing.refs += 1;
    } else {
      levelWatchers.set(id, { sender: event.sender, refs: 1 });
      event.sender.once("destroyed", () => {
        levelWatchers.delete(id);
        stopLevelsIfUnwatched();
      });
    }
    levelsUnsubscribe ??= player.onLevels(pushPlayerLevels);
    return { ok: true, available: player.levelsAvailable };
  });
  handle("player:unsubscribeLevels", (event) => {
    const id = event.sender.id;
    const existing = levelWatchers.get(id);
    if (!existing) return { ok: true };
    existing.refs -= 1;
    if (existing.refs <= 0) levelWatchers.delete(id);
    stopLevelsIfUnwatched();
    return { ok: true };
  });
  handle("player:unsubscribeState", (event) => {
    const id = event.sender.id;
    const existing = playerWatchers.get(id);
    if (!existing) return { ok: true };
    existing.refs -= 1;
    if (existing.refs <= 0) playerWatchers.delete(id);
    if (playerWatchers.size === 0 && playerUnsubscribe) {
      playerUnsubscribe();
      playerUnsubscribe = null;
    }
    return { ok: true };
  });
  /**
   * The devices mpv can see (PLAYER-11, DEC-055).
   *
   * Asked fresh every time the panel opens: interfaces come and go while the
   * app runs, and a cached list offers devices that are no longer there. A
   * structured refusal rather than a throw, because "there is no audio player"
   * is something the settings panel shows a person.
   */
  handle("player:audioDevices", async () => {
    try {
      return { ok: true as const, devices: await playback.listAudioDevices() };
    } catch (error) {
      return {
        ok: false as const,
        code: (error as { code?: string }).code ?? "player-error",
        error: (error as Error).message,
        devices: [] as Array<{ name: string; description: string }>,
      };
    }
  });
  handle(
    "player:setAudioSettings",
    async (_event, settings: { device?: string; exclusive?: boolean }) => {
      try {
        await playback.setAudioSettings(settings ?? {});
        return { ok: true as const };
      } catch (error) {
        return {
          ok: false as const,
          code: (error as { code?: string }).code ?? "player-error",
          error: (error as Error).message,
        };
      }
    },
  );
  handle("player:subscribeNotices", (event) => {
    const id = event.sender.id;
    const existing = noticeWatchers.get(id);
    if (existing) {
      existing.refs += 1;
    } else {
      noticeWatchers.set(id, { sender: event.sender, refs: 1 });
      event.sender.once("destroyed", () => noticeWatchers.delete(id));
    }
    noticeUnsubscribe ??= playback.onNotice(pushPlayerNotice);
    // Deliberately no replay of the last notice: see `noticeWatchers`. The one
    // exception is the media-key permission, which was decided before any
    // renderer existed and is still true now — see `reportMediaKeysUnavailable`.
    if (pendingMediaKeyNotice) {
      const notice = pendingMediaKeyNotice;
      pendingMediaKeyNotice = null;
      event.sender.send("player:notice", notice);
    }
    return { ok: true };
  });
  handle("player:unsubscribeNotices", (event) => {
    const id = event.sender.id;
    const existing = noticeWatchers.get(id);
    if (!existing) return { ok: true };
    existing.refs -= 1;
    if (existing.refs <= 0) noticeWatchers.delete(id);
    if (noticeWatchers.size === 0 && noticeUnsubscribe) {
      noticeUnsubscribe();
      noticeUnsubscribe = null;
    }
    return { ok: true };
  });
  handle("engine:subscribeJobEvents", (event, jobId: string) => {
    engine.subscribeJobEvents(jobId, event.sender.id, event.sender);
    return { ok: true };
  });
  handle("engine:unsubscribeJobEvents", (event, jobId: string) => {
    engine.unsubscribeJobEvents(jobId, event.sender.id);
    return { ok: true };
  });
  handle("dialog:openXml", async () => {
    const win = BrowserWindow.getFocusedWindow();
    const result = await showOpenDialogFor(win, {
      properties: ["openFile"],
      filters: [{ name: "Rekordbox XML", extensions: ["xml"] }],
    });
    if (result.canceled || result.filePaths.length === 0) {
      return { canceled: true as const };
    }
    return { canceled: false as const, filePath: result.filePaths[0] };
  });
  /**
   * Where a Rekordbox export goes (EXPORT-06, DEC-083). The dialog chooses a
   * file and nothing else: whether that file may be written is the engine's to
   * say when the export starts, so nothing here judges the path, and nothing
   * here starts an export — a cancelled dialog is simply an answer.
   */
  handle(
    "dialog:saveRekordboxExport",
    (_event, request?: { currentPath?: string | null }) =>
      chooseRekordboxExportDestination(
        {
          history: () => engine.getRekordboxExportHistory({ limit: 1 }),
          fallbackFolder: () => app.getPath("documents"),
          showSaveDialog: (options) =>
            showSaveDialogFor(BrowserWindow.getFocusedWindow(), options),
        },
        request,
      ),
  );
  /**
   * Where a set list goes (PREP-08, DEC-110). As the export's dialog: it
   * chooses a file and nothing else. The engine judges the path when it saves,
   * and nothing here saves; a cancelled dialog is simply an answer.
   */
  handle("dialog:saveSetList", (_event, request?: SetListDialogRequest) =>
    chooseSetListDestination(
      {
        store: setListFolders(),
        folderExists: isFolder,
        fallbackFolder: () => app.getPath("documents"),
        showSaveDialog: (options) =>
          showSaveDialogFor(BrowserWindow.getFocusedWindow(), options),
        now: () => new Date(),
      },
      request,
    ),
  );
  /**
   * The Log viewer's "Save as text file…" (M264). The page sends text and a few
   * words for the name, never a path: the file written is the one this dialog
   * chose, and `saveLogText` refuses what is not text or is too large.
   */
  handle("dialog:saveLogText", (_event, request: unknown) =>
    saveLogText(
      {
        showSaveDialog: (options) =>
          showSaveDialogFor(BrowserWindow.getFocusedWindow(), options),
        writeFile: async (filePath, text) => {
          await writeAtomic(filePath, text);
        },
        fallbackFolder: () => app.getPath("documents"),
        now: () => new Date(),
      },
      request,
    ),
  );
  handle(
    "dialog:saveExport",
    async (_event, options: { defaultPath?: string; format: string }) => {
      const win = BrowserWindow.getFocusedWindow();
      const format = options.format.toLowerCase();
      const filters =
        format === "json"
          ? [{ name: "JSON", extensions: ["json"] }]
          : format === "xlsx" || format === "excel"
            ? [{ name: "Excel", extensions: ["xlsx"] }]
            : [{ name: "CSV", extensions: ["csv"] }];
      const result = await showSaveDialogFor(win, {
        defaultPath: options.defaultPath,
        filters,
      });
      if (result.canceled || !result.filePath) {
        return { canceled: true as const };
      }
      return { canceled: false as const, filePath: result.filePath };
    },
  );
}

/**
 * `main.log`, in the engine's logs folder so "Open logs folder" and the support bundle carry it.
 * Started once the engine's start is in flight (its folder is asked of the engine, which waits
 * for that start); until then, and for a few seconds after, lines are held.
 */
let mainLog: MainLog | null = null;
let pageSwitchLog: PageSwitchLog | null = null;

function startMainLog(): void {
  if (mainLog !== null) return;
  const log = createMainLog({
    resolveDir: () => engine.getLogsDir().then((r) => r.logs_dir),
    fallbackDir: app.getPath("logs"),
  });
  mainLog = log;
  // Slow engine calls, by route, with no query and no id.
  setEngineCallSink((message, fields) => log.warn("bridge", message, fields));
  pageSwitchLog = createPageSwitchLog({ log, now: () => performance.now(), inFlight, callsBetween });
  log.info("app", "started", { version: app.getVersion(), platform: process.platform, arch: process.arch });
}

/**
 * HARDEN-04: what a killed write left behind (".<name>.cuepoint-tmp-<pid>") goes: in main's own
 * folder, where a set list was last saved and the last few folders exports went to. Once, after
 * the window shows, and never in the way of it.
 */
let sweptLeftoverTemps = false;
function sweepLeftoverTemps(): void {
  if (sweptLeftoverTemps) return;
  sweptLeftoverTemps = true;
  const settings = mainSettingsStore().read();
  const folders = [app.getPath("userData"), settings.setListFolder, ...settings.lastExportFolders].filter(
    (folder): folder is string => typeof folder === "string",
  );
  void sweepTempFilesAsync(new Set(folders)).catch(() => undefined);
}

/** B6: the engine copies earlier runs unpacked into the temp folder (every system; never rejects). */
const sweepEngineCopiesOnce = createOnceSweep(() => app.getPath("temp"));

async function createWindow(options: { startEngine?: boolean } = {}): Promise<void> {
  /**
   * The engine starts beside the window, not before it.
   *
   * This used to `await engine.start()`, so the app showed nothing at all —
   * no window, no splash — until the engine answered. On a packaged macOS
   * build that is about ten seconds of a dock icon and an empty screen, and
   * once the health budget was raised to cover a real cold start it would have
   * been up to the whole of it for an engine that never came up.
   *
   * The window has nothing to wait for: an engine call made while the engine
   * starts is held by the supervisor until it has answered (`readyClient()`),
   * so the first screen gets its data rather than a refusal it reads as "no
   * library", and the status strip says "Starting engine…" until `getStatus()`
   * says the engine has answered. Showing the
   * shell immediately and saying what is happening is both faster and more
   * honest than hiding the window and claiming, on arrival, that the engine
   * was connected when it was not.
   */
  // Not again for the window the recovery page's Reload opens: the engine is already up.
  if (options.startEngine !== false) {
    // Once a run, and listed before this run's engine unpacks its own copy (M3).
    sweepEngineCopiesOnce();
    void engine.start().then(
      (status) => breadcrumb("engine", status.connected ? "started" : "start did not connect"),
      (error: unknown) => {
        // Reached the person through `getStatus()`, which the strip already polls; a
        // rejection here would otherwise be an unhandled one. It is also reported,
        // once per launch (REPORT-04). This is only the start that throws: a start that
        // resolves unhealthy, or with no engine, is the supervisor's to report (REPORT-05).
        breadcrumb("engine", "failed to start");
        reportOnce("engine.start", error, { tags: { "engine.phase": "start" } });
      },
    );
  }

  startMainLog();

  const size = { ...DEFAULT_WINDOW_SIZE };
  // An end-to-end run's window goes where it asks and is shown without focus
  // (`testWindowPlacement.ts`); a person's opens where and how big it was when last closed (M491),
  // in the colour the app's theme last reported (M492), and is shown once it has drawn.
  const testDisplay = displayChoice(process.env[E2E_DISPLAY_ENV]);
  const placement = testDisplay
    ? testWindowPlacement(testDisplay, screen.getAllDisplays(), screen.getPrimaryDisplay(), size)
    : null;
  const remembered = mainSettingsStore().read();
  const theme = remembered.windowTheme ?? DEFAULT_WINDOW_THEME;
  // The title bar and the native menu follow the app's theme, not Windows' mode (M495, M496).
  nativeTheme.themeSource = theme.scheme;
  const opening = placeWindow(
    remembered.windowState,
    screen.getAllDisplays().map((display) => display.workArea),
    screen.getPrimaryDisplay().workArea,
  );

  const appIconPath = resolveAppIconPath({
    platform: process.platform,
    isPackaged: app.isPackaged,
    appPath: app.getAppPath(),
    resourcesPath: process.resourcesPath,
  });
  const win = new BrowserWindow({
    ...(placement
      ? size
      : {
          width: opening.width,
          height: opening.height,
          ...(opening.x !== undefined && opening.y !== undefined ? { x: opening.x, y: opening.y } : {}),
        }),
    ...WINDOW_MIN_SIZE,
    // Not shown until the page has drawn, and made in the theme's colour, so the first thing on
    // screen is the app's background and never a white frame (M492).
    show: false,
    backgroundColor: theme.background,
    // The menu bar stays out of the way and Alt brings it back; its shortcuts work either way (M496).
    autoHideMenuBar: true,
    ...(placement ? testWindowOptions(placement) : {}),
    // Windows and Linux show the window's own icon; macOS uses the bundle's (DIST-09).
    ...(appIconPath ? { icon: appIconPath } : {}),
    webPreferences: {
      preload: resolvePreloadPath(),
      contextIsolation: true,
      nodeIntegration: false,
      /**
       * Keep the renderer running while the window is in the background.
       *
       * Chromium throttles timers and delays task delivery in a background
       * renderer, which is right for a web page and wrong for a music player:
       * CuePoint is used with something else in front of it, and a throttled
       * renderer stops the position moving, stops the queue panel updating and
       * delays replies from main until the window is touched again. Found by
       * PLAYER-11's settings test, where an answer main had already sent sat
       * undelivered until the next interaction.
       */
      backgroundThrottling: false,
    },
  });

  mainWindow = win;
  watchRenderer(win);
  const fullScreen = createWindowFullScreen(win, (on) => {
    if (!win.isDestroyed()) win.webContents.send("window:fullScreenChanged", on);
  });
  mainWindowFullScreen = fullScreen;
  win.on("closed", () => {
    if (mainWindowFullScreen === fullScreen) mainWindowFullScreen = null;
  });
  // macOS keeps the app running with no window; `dispose` stopped the renewal then, so restart it.
  beatportSignIn?.resume();
  win.on("closed", () => {
    // Only the main window closing ends the sign-in renewal: a stray extra window closing must not (Y4).
    if (mainWindow !== win) return;
    mainWindow = null;
    // A hidden renewal window would otherwise keep the app from quitting (no `window-all-closed`).
    beatportSignIn?.dispose();
  });

  // The window shows the app's own page and nothing else (DIST-07 review): no new windows, and
  // no navigation away, whatever a link, a drop or a script asks. Pages open in the browser only
  // through the narrow helpers above.
  const ownPages = {
    devUrl: isDev ? DEV_URL : null,
    indexUrl: pathToFileURL(path.join(__dirname, "../renderer/dist/index.html")).href,
  };
  win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  const keepToOwnPages = (event: { preventDefault: () => void }, url: string) => {
    if (!isOwnPage(url, ownPages)) event.preventDefault();
  };
  win.webContents.on("will-navigate", keepToOwnPages);
  win.webContents.on("will-redirect", keepToOwnPages);

  // Held on focus and given back on blur, so the keys belong to whatever the
  // user is looking at (PLAYER-12).
  win.on("focus", () => {
    breadcrumb("window", "focus");
    mediaKeys.acquire();
  });
  win.on("blur", () => {
    breadcrumb("window", "blur");
    mediaKeys.release();
  });
  win.on("closed", () => mediaKeys.release());
  // Windows shutting down or logging off ends the process without will-quit (L2).
  win.on("session-end", endSession);
  if (win.isFocused()) mediaKeys.acquire();
  if (placement) {
    // macOS still fits a new window to a small screen; resized now, with
    // `enableLargerThanScreen` set, it keeps the size the tests expect.
    win.setSize(size.width, size.height);
    win.showInactive();
    void integrity.afterFirstPaint();
  } else {
    // Shown when the page first paints; a page that never does is shown after a few seconds, so a
    // broken load is a visible window with an error rather than none at all (M492).
    let shown = false;
    const reveal = (): void => {
      if (shown || win.isDestroyed()) return;
      shown = true;
      if (opening.maximized) win.maximize();
      win.show();
      sweepLeftoverTemps();
      // After the window is up, and not waited for: the check follows the engine's own answers.
      void integrity.afterFirstPaint();
    };
    win.once("ready-to-show", reveal);
    setTimeout(reveal, 5000).unref();

    // Remember the size, the place and whether it was maximised, once the window has been still
    // and again as it closes (M491).
    const keeper = createWindowStateSaver({
      window: win,
      save: (state) => {
        mainSettingsStore().update({ windowState: state });
      },
    });
    win.on("resize", () => keeper.schedule());
    win.on("move", () => keeper.schedule());
    win.on("maximize", () => keeper.schedule());
    win.on("unmaximize", () => keeper.schedule());
    win.on("close", () => keeper.flush());
  }

  // The first load starts the updater's clock: 10 s from now, then every 4 hours (DIST-06).
  win.webContents.once("did-finish-load", () => updater.start());

  // Ctrl+=, Ctrl+- and Ctrl+0 step the Size setting (FLW-20). The page is never zoomed, by
  // a pinch or by Ctrl and the wheel either, or the two would fight over how big it is.
  void win.webContents.setVisualZoomLevelLimits(1, 1);
  win.webContents.on("zoom-changed", () => win.webContents.setZoomFactor(1));

  if (isDev) {
    // The `engine` and engine-version query parameters this once carried were
    // read by nothing — searched before removing — and carrying them was the
    // only reason the window had to wait for the engine at all. The renderer
    // asks the bridge, which is the answer that stays right afterwards.
    await loadOwnPage(() => win.loadURL(DEV_URL));
    win.webContents.openDevTools({ mode: "detach" });
  } else {
    await loadOwnPage(
      () => win.loadFile(path.join(__dirname, "../renderer/dist/index.html")),
      () => pageGoneThisRun,
    );
  }
}

// A test window is shown without focus and often behind another. Windows then
// counts it hidden and stops painting it, and the Library's rows never drew.
if (displayChoice(process.env[E2E_DISPLAY_ENV]) !== null) {
  app.commandLine.appendSwitch("disable-features", "CalculateNativeWinOcclusion");
  app.commandLine.appendSwitch("disable-backgrounding-occluded-windows");
}

app.whenReady().then(onlyIfFirst(firstInstance, () => {
  // A second copy has already exited (`enforceSingleInstance`) and starts nothing.
  breadcrumb("app", "ready");
  // The window may copy and go full screen; every other browser permission is denied (L4).
  installPermissionHandlers(session.defaultSession);
  // What an installed update left behind goes, and a first launch of an updating build marks
  // its own version as seen so "What's new" offers nothing for it (DEC-172).
  if (app.isPackaged) {
    pruneInstalledUpdates(updatesDir(), app.getVersion(), (version, current) => compareVersions(version, current) <= 0);
  }
  updateNotes.noteLaunch();
  // An install handed off last time that did not take is reported now, once.
  updater.reportPendingInstall();
  appMenu = installAppMenu({
    Menu,
    getWindow: () => BrowserWindow.getAllWindows()[0] ?? null,
    platform: ((): MenuPlatform =>
      process.platform === "darwin" || process.platform === "win32" ? process.platform : "linux")(),
    packaged: app.isPackaged,
  });
  registerIpcHandlers();
  registerRecoveryHandlers();
  engine.watchPower(powerMonitor);
  void createWindow();
}));

// The quit is going ahead, cleanup finished or not (`quitAfter` lets it through after 5 s).
// An install not started by now waits for the next quit rather than starting in a dying process.
app.on("will-quit", () => {
  // Also here, synchronously: a cleanup that overran its time or threw (a player that would not
  // dispose) still ends the session properly. Releasing twice is harmless.
  sessionMarker.release();
  updater.closeInstalls();
});

app.on("window-all-closed", () => {
  breadcrumb("app", "window-all-closed");
  beatportSignIn?.dispose();
  if (process.platform !== "darwin") app.quit();
});

// A window's page or a helper process (GPU, utility) that died, with why. A clean
// exit is not reported. The SDK's own `ChildProcess` integration is off, so each
// is reported once, here (REPORT-04).
app.on("render-process-gone", (_event, contents, details) => {
  reportProcessGone("renderer", details);
  if (contents === mainWindow?.webContents) pageGoneThisRun = true;
  // The main window's page only: reloaded once, or the recovery page on a second stop (HARDEN-05).
  if (mainWindow && !mainWindow.isDestroyed() && contents === mainWindow.webContents) {
    rendererWatchdog?.noteGone();
    rendererRecovery.handle(details);
  }
});
// Two graphics crashes in one run: this version's next launches start without acceleration.
const noteChildGone = createGpuCrashWatch(() => {
  breadcrumb("app", "graphics acceleration off from the next launch");
  try {
    mainSettingsStore().update({ softwareGraphicsFor: app.getVersion() });
  } catch {
    // Not remembered: the next launch tries the graphics card again.
  }
});
app.on("child-process-gone", (_event, details) => {
  reportProcessGone(details.type, details);
  noteChildGone(details);
  noteSoftwareLaunchChildGone?.(details);
});

// The player's state, as a trail: running, reconnecting, or why it gave up. Only
// when reporting is set up, and only a change.
if (reportingOn) {
  let lastPlayerStatus = "";
  player.onSnapshot((snapshot) => {
    const { running, reconnecting, error } = snapshot.status;
    const now = `${running ? "running" : "stopped"}${reconnecting ? " reconnecting" : ""}${error ? " failed" : ""}`;
    if (now === lastPlayerStatus) return;
    lastPlayerStatus = now;
    breadcrumb("player", now);
  });
  // A file that would not play is the user's (missing, unreadable): a step, never an event.
  playback.onNotice((notice) => {
    breadcrumb("player", "notice", { kind: notice.kind, count: notice.count, stopped: notice.stopped });
  });
}

// Held until it has finished: Electron does not wait for an async
// `before-quit` listener, and this one used to lose the race to the quit and
// leave the engine running (EXPORT-07).
quitAfter(app, async () => {
  markQuitting();
  quitStarted = true;
  // A restore under way is waited for (never cut short: it may be mid-swap), and the engine is
  // not started again behind this quit. Before anything is stopped, and before an update installs.
  backups.beginQuit();
  await backups.settled();
  beatportSignIn?.dispose();
  // The sign-in log's last lines, best effort: never held up for more than a moment.
  await Promise.race([
    beatportSignInLog?.close().catch(() => undefined),
    new Promise<void>((resolve) => setTimeout(resolve, 1_500).unref?.()),
  ]);
  breadcrumb("app", "before-quit");
  const tasks: Array<Promise<unknown>> = [];
  if (privacyExitPrefs.clearCacheOnExit) tasks.push(engine.clearCuepointCache());
  if (privacyExitPrefs.clearLogsOnExit) tasks.push(engine.clearCuepointLogs());
  if (tasks.length > 0) {
    await Promise.allSettled(tasks);
  }
  // Chromium commits localStorage to disk on a delay, and a quit inside it
  // loses the last write: a repeat mode changed just before quitting came back
  // as the one before it (PLAYER-07).
  session.defaultSession.flushStorageData();
  beatportSignInSession?.flushStorageData();
  // Given back before anything else: an accelerator still registered at quit
  // takes the machine's media keys away from whatever the user turns to next.
  mediaKeys.release();
  // The player first: a leaked mpv still holding an audio device after
  // CuePoint exits is the worst failure this phase can ship.
  playback.dispose();
  await player.dispose();
  updater.stop();
  try {
    await engine.stop();
  } finally {
    // This session ended properly: the next start finds no marker (HARDEN-03).
    sessionMarker.release();
    // The very last step, after the player and the engine are gone: an update that is ready
    // starts its install, with a relaunch only if Restart now asked (DIST-06, fact 8).
    updater.installAtQuit(process.pid);
    // On Windows the installer may need starting directly if its watcher gave up (ELECTRON-F).
    await updater.installStarting();
  }
}, {
  // A restore under way is waited for, so the quit's limit is its own (read when the quit starts).
  timeoutMs: () =>
    backups.isRestoring()
      ? RESTORE_TIMEOUT_MS + 60_000
      : QUIT_CLEANUP_TIMEOUT_MS + (updater.installPending() ? WATCHER_START_WAIT_MS + 1_000 : 0),
});

/** Which Play request is the newest: a slow whole-view lookup that was overtaken drops itself (Q3). */
const playRequests = createLatestWins();

/** Windows shutdown or logoff: stop the children, flush storage, then release the session marker (L2). */
const endSession = createSessionEnd({
  stopEngine: () => engine.stop(),
  stopPlayer: () => player.dispose(),
  flushStorage: () => {
    session.defaultSession.flushStorageData();
    beatportSignInSession?.flushStorageData();
  },
  releaseMarker: () => sessionMarker.release(),
  isRestoring: () => backups.isRestoring(),
});

app.on("activate", onlyIfFirst(firstInstance, () => {
  if (BrowserWindow.getAllWindows().length === 0) {
    // A window reopened from the Dock must not restart a healthy (or starting) engine: that
    // would end the job it is running (M7).
    void createWindow({ startEngine: engineNeedsStart(engine.getStatus()) });
  }
}));
