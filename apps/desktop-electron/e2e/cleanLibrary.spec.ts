/**
 * Clean in the Library and the Inspector, in the running app (CLEAN-13).
 *
 * The component tests drive every control over a faked bridge. This drives
 * them against a real engine, a real preload and real files, for what only
 * that can show: a typed value reaches the table marked with its source and is
 * reverted from History; a batch edit is reverted from Activity; tags are
 * previewed, written into a real MP3 and restored; and the Clean columns and
 * filters read what the engine really sends.
 *
 * Nothing here matches, so Beatport is never reached. Each launch gets its own
 * `--user-data-dir` and `CUEPOINT_HOME`, and the audio is a copy of the
 * repository's fixture.
 */
import { test, expect, type ElectronApplication, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { rememberHome, rememberWindow, withEngineEvidence } from "./support/engineEvidence";
import { waitForEngine } from "./engineReady";
import { openAddFilter } from "./addFilter";
import { selectAllMatching } from "./filterRow";
import { showTrackDetails } from "./rowClick";
import { launchElectron } from "./support/launchApp";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const DESKTOP_ROOT = path.resolve(__dirname, "..");
const REPO_ROOT = path.resolve(__dirname, "..", "..", "..");
const TONE = path.join(REPO_ROOT, "src", "tests", "fixtures", "audio", "tone.mp3");

/** The Python the development engine runs on, found the way the supervisor finds it. */
function python(): string {
  if (process.env.CUEPOINT_PYTHON) return process.env.CUEPOINT_PYTHON;
  const local =
    process.platform === "win32"
      ? path.join(REPO_ROOT, ".venv", "Scripts", "python.exe")
      : path.join(REPO_ROOT, ".venv", "bin", "python");
  if (existsSync(local)) return local;
  return process.platform === "win32" ? "python" : "python3";
}

/**
 * Store an answered match for the first track, as the matcher would have,
 * through the engine's own repository: Beatport is never asked.
 */
const SEED_MATCH = `
from cuepoint.models.beatport_candidate import BeatportCandidate
from cuepoint.models.result import TrackResult
from cuepoint.models.track import Track
from cuepoint.services import interfaces
from cuepoint.services.bootstrap import bootstrap_services
from cuepoint.utils.di_container import get_container

bootstrap_services()
container = get_container()
tracks = container.resolve(interfaces.ITrackRepository)
track = next(t for t in tracks.list_all() if t.title == "Tone One")
def candidate(number, score, winner, **values):
    fields = dict(url=f"https://www.beatport.com/track/tone/{number}", title="Tone One",
        artists=track.artist, label="Afterlife", release_date="2021-03-01", bpm=122.0,
        key="A Minor", genre="Melodic House & Techno", score=score, title_sim=95,
        artist_sim=95, query_index=1, query_text="q", candidate_index=1, base_score=score,
        bonus_year=0, bonus_key=0, guard_ok=True, reject_reason="", elapsed_ms=1,
        is_winner=winner, release_year=2021, release_name="A Release")
    fields.update(values)
    return BeatportCandidate(**fields)
best = candidate(1, 97.0, True)
result = TrackResult(playlist_index=1, title=track.title, artist=track.artist, matched=True,
    best_match=best, candidates=[best, candidate(2, 60.0, False, title="Tone One (Extended Mix)")],
    match_score=97.0)
stored = container.resolve(interfaces.IMatchRepository).add_attempt(
    track.id, "e2e", result, Track(title=track.title, artist=track.artist))
container.resolve(interfaces.IMatchStateService).apply_attempt(stored)
`;

function seedMatch(cuepointHome: string) {
  execFileSync(python(), ["-c", SEED_MATCH], {
    env: { ...process.env, CUEPOINT_HOME: cuepointHome, PYTHONPATH: path.join(REPO_ROOT, "src") },
    stdio: "inherit",
  });
}

/** Two real MP3s and one path with nothing at it. */
function writeExport(dir: string): { xml: string; files: string[] } {
  const music = path.join(dir, "music");
  mkdirSync(music, { recursive: true });
  const names = ["Tone One", "Tone Two", "Gone"];
  const files: string[] = [];
  const tracks = names.map((name, i) => {
    const file = path.join(music, `${i}.mp3`);
    if (name !== "Gone") copyFileSync(TONE, file);
    files.push(file);
    // A Rekordbox Location is a file URL: "file://localhost/" then the path
    // with no leading slash. Dropping the strip left "file://localhost//var/..."
    // on macOS, whose doubled slash the file check reads as a UNC share
    // ("//server/share") and reports every file under it as missing.
    const location = "file://localhost/" + file.replace(/\\/g, "/").replace(/^\/+/, "");
    return (
      `<TRACK TrackID="${i + 1}" Name="${name}" Artist="Artist ${i + 1}" ` +
      `Genre="House" Tonality="8A" AverageBpm="124.00" Year="2020" TotalTime="1" Location="${location}"/>`
    );
  });
  const xml = path.join(dir, "collection.xml");
  writeFileSync(
    xml,
    `<?xml version="1.0" encoding="UTF-8"?>
<DJ_PLAYLISTS Version="1.0.0">
  <COLLECTION Entries="3">
${tracks.join("\n")}
  </COLLECTION>
  <PLAYLISTS><NODE Name="ROOT" Type="0"/></PLAYLISTS>
</DJ_PLAYLISTS>
`,
    "utf-8",
  );
  return { xml, files };
}

function launch(userDataDir: string, cuepointHome: string): Promise<ElectronApplication> {
  const env = { ...process.env, NODE_ENV: "production", CUEPOINT_HOME: cuepointHome } as Record<
    string,
    string
  >;
  delete env.ELECTRON_RUN_AS_NODE;
  return launchElectron({ cwd: DESKTOP_ROOT, args: [".", `--user-data-dir=${userDataDir}`], env }).then((app) => {
    rememberHome(app, cuepointHome);
    return app;
  });
}

async function ready(app: ElectronApplication): Promise<Page> {
  const window = await app.firstWindow({ timeout: 60_000 });
  rememberWindow(window, app);
  await window.evaluate(() => ((localStorage.setItem("cuepoint-onboarding-complete", "1"), localStorage.getItem("cuepoint-ui-lab-scale") === "1.25" && localStorage.removeItem("cuepoint-ui-lab-scale")), localStorage.setItem("cuepoint-phase14-note-seen", "1")));
  await window.reload();
  await window.locator("main.app-main .screen:visible").waitFor({ timeout: 30_000 });
  await waitForEngine(window);
  return window;
}

async function importAndCheck(window: Page, xmlPath: string) {
  const started = await withEngineEvidence(window, "startLibraryImport", () =>
    window.evaluate((file) => window.cuepoint!.startLibraryImport!({ xml_path: file }), xmlPath),
  );
  await expect
    .poll(
      async () =>
        (await withEngineEvidence(window, "getJob", () => window.evaluate((id) => window.cuepoint!.getJob!(id), started.job_id)))!
          .state,
      { timeout: 60_000 },
    )
    .toBe("succeeded");
  // The file check follows the import on its own (CLEAN-07); a write needs it.
  await expect
    .poll(
      async () => {
        const health = await withEngineEvidence(window, "getLibraryHealth", () =>
          window.evaluate(() => window.cuepoint!.getLibraryHealth!()),
        );
        return health.counts.find((count) => count.id === "missing_files")?.count;
      },
      { timeout: 60_000 },
    )
    .toBe(1);
  // And nothing else may hold the files when a write starts.
  await expect
    .poll(
      async () =>
        (await withEngineEvidence(window, "listJobs", () => window.evaluate(() => window.cuepoint!.listJobs!({ state: "active" }))))
          .active_count,
      { timeout: 60_000 },
    )
    .toBe(0);
  // The Library is home (DEC-100), so it is already open, and it reads the
  // library when it loads: an import made behind its back, through the bridge,
  // is seen on the next load — as it would be after a relaunch.
  await window.reload();
  await window.locator("main.app-main .screen:visible").waitFor({ timeout: 30_000 });
}

function row(window: Page, title: string) {
  return window.getByRole("grid", { name: "Library tracks" }).getByRole("row").filter({ hasText: title });
}

test.describe("Clean in the Library (CLEAN-13)", () => {
  let userDataDir: string;
  let cuepointHome: string;
  let workspace: string;

  test.beforeEach(() => {
    userDataDir = mkdtempSync(path.join(tmpdir(), "cuepoint-e2e-"));
    cuepointHome = mkdtempSync(path.join(tmpdir(), "cuepoint-home-"));
    workspace = mkdtempSync(path.join(tmpdir(), "cuepoint-xml-"));
  });

  test.afterEach(() => {
    for (const dir of [userDataDir, cuepointHome, workspace]) {
      rmSync(dir, { recursive: true, force: true });
    }
  });

  test("Rekordbox keys with no matches show as the file's key, marked unchecked (PAGES-15, DEC-324)", async () => {
    const app = await launch(userDataDir, cuepointHome);
    try {
      const window = await ready(app);
      await importAndCheck(window, writeExport(workspace).xml);
      await window.getByRole("link", { name: "Library" }).click();
      const tone = row(window, "Tone One");
      await expect(tone).toBeVisible({ timeout: 30_000 });
      // The file says 8A and no Beatport match or correction gives a key: the file's key shows,
      // marked "?" as not checked on Beatport (DEC-324).
      await expect(tone.locator('[data-column="key"]')).toHaveText("8A?, from your file, not checked on Beatport yet");
      await tone.getByText("Tone One").click();
      const inspector = await showTrackDetails(window);
      await expect(inspector.getByTestId("track-key")).toContainText("8A");
      const resolved = await window.evaluate(async () => {
        const rows = await window.cuepoint!.browseLibrary!({ limit: 10 });
        return rows.tracks.map((t) => ({ key: t.key, effective: t.effective_key, source: t.key_source }));
      });
      // Nothing checked it: the engine's checked key is still none, the shown one is the file's.
      expect(resolved.length).toBeGreaterThan(0);
      expect(resolved.every((t) => t.key === "8A" && t.source === "file")).toBe(true);
    } finally {
      await app.close();
    }
  });

  test("a typed value is marked in the table and reverted from History", async () => {
    const app = await launch(userDataDir, cuepointHome);
    try {
      const window = await ready(app);
      await importAndCheck(window, writeExport(workspace).xml);
      await window.getByRole("link", { name: "Library" }).click();
      await row(window, "Tone One").getByText("Tone One").click();

      const inspector = await showTrackDetails(window);
      // Edit values… is under the Yours tab.
      await inspector.getByRole("tab", { name: "Yours" }).click();
      await inspector.getByRole("button", { name: "Edit values…" }).click();
      const dialog = window.getByRole("dialog", { name: "Edit values" });
      await expect(dialog).toContainText("Now: not set");
      await dialog.getByLabel("Key value").fill("11A");
      // The button names the change and its count (DEC-267).
      await dialog.getByRole("button", { name: "Change 1 track" }).click();
      await expect(dialog).toHaveCount(0, { timeout: 15_000 });

      // The table shows the typed value, marked, and says where it came from.
      const mark = row(window, "Tone One").getByRole("img", { name: /^Key typed by you\. CuePoint uses Beatport.s key, not Rekordbox.s\./ });
      await expect(mark).toBeVisible({ timeout: 15_000 });
      await expect(row(window, "Tone One")).toContainText("11A");
      await expect(inspector.getByTestId("track-key")).toContainText("11A");
      // The panel lists what was edited, folded open by itself.
      await expect(inspector.getByRole("button", { name: /^Your values · 1 edited/ })).toHaveAttribute(
        "aria-expanded",
        "true",
      );

      // The engine refuses a BPM it cannot hold, in its own words.
      await inspector.getByRole("button", { name: "Edit values…" }).click();
      await dialog.getByLabel("BPM value").fill("400");
      await dialog.getByRole("button", { name: "Change 1 track" }).click();
      // In the engine's words, not wrapped in Electron's.
      await expect(dialog.getByRole("alert")).toHaveText(/^bpm must be between 20 and 300/);
      await dialog.getByRole("button", { name: "Cancel" }).click();

      // Reverted from History, the imported value shows again, unmarked.
      await inspector.getByRole("button", { name: /^History/ }).click();
      await inspector.getByRole("button", { name: /^Undo: Your key/ }).click();
      await expect(row(window, "Tone One").getByRole("img")).toHaveCount(0, { timeout: 15_000 });
      // With the correction gone the Key column falls back to the file's key, unchecked (DEC-324).
      await expect(row(window, "Tone One").locator('[data-column="key"]')).toHaveText("8A?, from your file, not checked on Beatport yet");
      await expect(inspector.getByRole("button", { name: /^Your values · none edited/ })).toBeVisible();
    } finally {
      await app.close();
    }
  });

  test("a batch edit is reverted from Activity, and Clean columns and filters read the engine", async () => {
    const app = await launch(userDataDir, cuepointHome);
    try {
      const window = await ready(app);
      await importAndCheck(window, writeExport(workspace).xml);
      await window.getByRole("link", { name: "Library" }).click();
      await expect(row(window, "Tone Two")).toBeVisible({ timeout: 30_000 });

      // M116: no Select all in the filter row; Ctrl+A selects everything the view matches.
      await selectAllMatching(window);
      // The bar's groups hold the entries the right-click menu does (FLW-8): Beatport ▸
      // opens Clean with the selection, and More ▸ holds Edit values….
      const bar = window.getByRole("toolbar", { name: "Selection" });
      await bar.getByRole("button", { name: "Beatport", exact: true }).click();
      const beatport = window.getByRole("menu");
      for (const entry of ["Match on Beatport…", "Review these matches", "Use Beatport values…"]) {
        await expect(beatport.getByRole("menuitem", { name: entry, exact: true })).toBeVisible();
      }
      await window.keyboard.press("Escape");
      await bar.getByRole("button", { name: "More", exact: true }).click();
      const menu = window.getByRole("menu");
      for (const entry of ["Edit values…", "Show in folder"]) {
        await expect(menu.getByRole("menuitem", { name: entry, exact: true })).toBeVisible();
      }
      // Saving into the files is not in More.
      await expect(menu.getByRole("menuitem", { name: "Sync to files…" })).toHaveCount(0);
      await menu.getByRole("menuitem", { name: "Edit values…" }).click();
      // The editor opens at once, in place on the Library, over the three tracks chosen (K4).
      const dialog = window.getByRole("dialog", { name: "Edit values" });
      await dialog.getByRole("textbox", { name: "BPM value" }).fill("126");
      await dialog.getByRole("button", { name: "Change 3 tracks" }).click();
      await expect(window.getByText(/Set the BPM to 126 on 3 tracks/)).toBeVisible({ timeout: 15_000 });
      await window.getByRole("link", { name: "Library" }).click();
      // The BPM cell itself: the row's text runs its cells together.
      await expect(row(window, "Tone Two").locator('[data-column="bpm"]')).toHaveText(/^126/, { timeout: 15_000 });

      // Reverted as one, from the batch's own entry.
      // From the strip's button: Control+Shift+A at this point sometimes opened nothing on the CI
      // runners, with no dialog in the way and the engine's batch recorded (10-30).
      await window.getByRole("button", { name: "Activity", exact: true }).click();
      const activity = window.getByRole("dialog", { name: "Activity" });
      // The batch's own entry; its revert is recorded as another, which names it.
      const entry = activity
        .getByRole("listitem")
        .filter({ hasText: /Set the BPM to 126(\.0)? on 3 tracks/ })
        .filter({ hasNotText: "changes of" });
      // M450: the batch button reads "Undo all of these".
      try {
        await entry.getByRole("button", { name: "Undo all of these" }).click();
      } catch (cause) {
        // Sometimes red in CI and never here: say what Activity held, so the next red run names why.
        const shown = await activity
          .getByRole("listitem")
          .evaluateAll((items) =>
            items.map((item) => {
              const buttons = [...item.querySelectorAll("button")].map(
                (button) => `[${button.textContent?.trim()}${button.disabled ? " (disabled)" : ""}]`,
              );
              return `${item.textContent?.replace(/\s+/g, " ").trim()} ${buttons.join(" ")}`;
            }),
          )
          .catch((error: unknown) => [`(could not read the list: ${String(error)})`]);
        const feed = await window
          .evaluate(() => window.cuepoint!.getRecentActivity!({ limit: 10 }))
          .then((read) => read.events.map((event) => `${event.type} ${JSON.stringify(event.detail ?? {})}`))
          .catch((error: unknown) => [`(could not read the feed: ${String(error)})`]);
        // Name every dialog on screen, in case another one sits over Activity.
        const dialogs = await window
          .evaluate(() =>
            [...document.querySelectorAll('[role="dialog"], [role="alertdialog"]')]
              .filter((node) => (node as HTMLElement).offsetParent !== null || getComputedStyle(node).position === "fixed")
              .map((node) => {
                const named = node.getAttribute("aria-label") ?? document.getElementById(node.getAttribute("aria-labelledby") ?? "")?.textContent;
                return `${named ?? "(no name)"} modal=${node.getAttribute("aria-modal")} text=${node.textContent?.replace(/\s+/g, " ").trim().slice(0, 160)}`;
              }),
          )
          .catch((error: unknown) => [`(could not read the dialogs: ${String(error)})`]);
        throw new Error(
          `${String(cause)}\nDialogs on screen:\n${dialogs.join("\n")}\nActivity showed ${shown.length} entries:\n${shown.join("\n")}\nThe engine's newest events:\n${feed.join("\n")}`,
        );
      }
      await entry.getByRole("button", { name: "Undo", exact: true }).click();
      await expect(entry).toContainText("Undid 3 changes.", { timeout: 15_000 });
      await window.keyboard.press("Escape");
      await expect(activity).toHaveCount(0);
      await expect(row(window, "Tone Two").locator('[data-column="bpm"]')).toHaveText("124", { timeout: 15_000 });
      await expect(row(window, "Tone Two").getByRole("img")).toHaveCount(0);

      // The Clean columns, as the engine answers them.
      // M404/D33: the corner button is "Columns", without "…".
      await window.getByRole("button", { name: "Columns", exact: true }).click();
      const picker = window.getByRole("dialog");
      await picker.getByRole("checkbox", { name: "Match" }).check();
      await picker.getByRole("checkbox", { name: "File status" }).check();
      await window.keyboard.press("Escape");
      await expect(row(window, "Gone")).toContainText("Missing");
      await expect(row(window, "Tone One")).toContainText("Present");
      await expect(row(window, "Tone One")).toContainText("Not looked up yet");

      // A fixed-value field is a choice, and its chip reads the name.
      await openAddFilter(window);
      await window.getByRole("combobox", { name: "Field" }).selectOption({ label: "File status" });
      await window.getByRole("combobox", { name: "File status" }).selectOption({ label: "Missing" });
      await window.locator(".cp-filter-bar__builder").getByRole("button", { name: "Add filter", exact: true }).click(); // M110
      await expect(window.getByText("File status is Missing")).toBeVisible();
      await expect(row(window, "Gone")).toBeVisible();
      await expect(row(window, "Tone One")).toHaveCount(0);
    } finally {
      await app.close();
    }
  });

  test("the Library draws no save bar, even with a value that is not in the files", async () => {
    const app = await launch(userDataDir, cuepointHome);
    try {
      const window = await ready(app);
      const { xml } = writeExport(workspace);
      await importAndCheck(window, xml);
      await window.getByRole("link", { name: "Library" }).click();
      // Give Tone One a key of its own, so there is a value the files lack.
      await window.evaluate(async () => {
        const found = await window.cuepoint!.browseLibrary!({ q: "Tone One", limit: 1 });
        await window.cuepoint!.setTrackOverrides!({ trackId: found.tracks[0]!.id!, key: "5A" });
      });
      await window.reload();
      const screen = window.locator("main.app-main .screen:visible");
      await screen.waitFor({ timeout: 30_000 });
      await expect(row(window, "Tone One")).toBeVisible({ timeout: 30_000 });
      // Syncing into the files is per playlist, on Clean: the Library has no bar for it.
      await expect(screen.getByRole("region", { name: "Sync to files" })).toHaveCount(0);
      await expect(screen.getByRole("button", { name: "Sync to files…" })).toHaveCount(0);
    } finally {
      await app.close();
    }
  });

  test("the Beatport section shows the match, and opens the track on the Clean page", async () => {
    const app = await launch(userDataDir, cuepointHome);
    try {
      const window = await ready(app);
      await importAndCheck(window, writeExport(workspace).xml);
      seedMatch(cuepointHome);
      await window.getByRole("link", { name: "Library" }).click();
      await row(window, "Tone One").getByText("Tone One").click();
      await showTrackDetails(window);

      // Overview says how the match stands; the Beatport tab says the rest.
      await expect(window.getByTestId("track-fact-beatport")).toContainText("Confirmed", { timeout: 15_000 });
      await window.getByRole("tab", { name: "Beatport" }).click();
      const zone = window.getByRole("tabpanel", { name: "Beatport" });
      await expect(zone).toContainText("Confirmed automatically", { timeout: 15_000 });
      // D16: a table of Rekordbox's values against Beatport's, the Beatport cell marked where it differs.
      const genre = zone.locator('[data-field="genre"]');
      await expect(genre.locator("td").nth(0)).toHaveText("House");
      await expect(genre.locator("td").nth(1)).toHaveText("Melodic House & Techno");
      await expect(genre.locator("td").nth(1)).toHaveClass(/cp-track-beatport__differs/);
      // Applying Beatport's values is Match's and the Library's Beatport menu's job, not this panel's.
      await expect(zone.getByRole("button", { name: /^Apply/ })).toHaveCount(0);

      await window.evaluate(async () => {
        const found = await window.cuepoint!.browseLibrary!({ q: "Tone One", limit: 1 });
        await window.cuepoint!.applyMatch!({ fields: ["genre"], track_id: found.tracks[0]!.id! });
      });
      // Leave and come back so the table and the panel read the track again.
      await window.getByRole("link", { name: "Clean" }).click();
      await window.getByRole("link", { name: "Library" }).click();
      await row(window, "Tone One").getByText("Tone One").click();
      await showTrackDetails(window);
      // Used now equals Beatport's: Rekordbox's cell says what is used, and Beatport's no longer differs (D16).
      await window.getByRole("tab", { name: "Beatport" }).click();
      await expect(genre.locator("td").nth(0)).toContainText("Using Melodic House & Techno", { timeout: 15_000 });
      await expect(genre.locator("td").nth(1)).not.toHaveClass(/cp-track-beatport__differs/);
      await expect(
        row(window, "Tone One").getByRole("img", { name: /^Genre applied from Beatport\. In Rekordbox it is House\./ }),
      ).toBeAttached();

      // D16: the tab's link to Clean is "Open in Clean".
      await zone.getByRole("button", { name: "Open in Clean" }).click();
      // It opens Match, on the library's review, with the track's details beside the list.
      await expect(window.getByRole("tab", { name: /^Match/, selected: true })).toBeVisible({ timeout: 15_000 });
      // No Review tab (D13): the review fills the body, with a way back in the row above it.
      await expect(window.getByRole("region", { name: "Review All tracks" })).toBeVisible({
        timeout: 15_000,
      });
      const details = window.getByRole("complementary", { name: /^Candidates for / });
      await expect(details.locator(".review-card__title")).toHaveText("Tone One", { timeout: 15_000 });

      // With the cards and the Inspector both full, the window itself
      // never scrolls: each part scrolls on its own.
      const page = await window.evaluate(() => ({
        scroll: document.scrollingElement!.scrollHeight,
        height: document.scrollingElement!.clientHeight,
      }));
      expect(page.scroll).toBeLessThanOrEqual(page.height);
    } finally {
      await app.close();
    }
  });
});
