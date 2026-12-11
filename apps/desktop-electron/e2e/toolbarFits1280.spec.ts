/**
 * Every toolbar fits at 1280 x 800 with Details open (R2 A).
 *
 * A bar that is too narrow for its controls wraps: the right-end group goes to the next line, and no
 * button is folded, squeezed or drawn past the bar or the window. The bars checked are Clean's two
 * rows (the playlists and a review), the Library's and Discover's, with the Details column open,
 * which is what takes the width. The Beatport answers are the journey fixture's, so Clean has a
 * review to open; nothing reaches Beatport.
 *
 * A box measure of the running app, modelled on headerFits.spec.ts and narrowWidths.spec.ts.
 */
import { test, expect, type ElectronApplication, type Page } from "@playwright/test";
import { copyFileSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { waitForEngine } from "./engineReady";
import { setInnerSize } from "./windowSizes";
import { launchElectron } from "./support/launchApp";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const DESKTOP_ROOT = path.resolve(__dirname, "..");
const REPO_ROOT = path.resolve(__dirname, "..", "..", "..");
const TONE = path.join(REPO_ROOT, "src", "tests", "fixtures", "audio", "tone.mp3");
const BEATPORT = path.join(REPO_ROOT, "src", "tests", "fixtures", "beatport", "journey", "fixture.json");

const NAMES = ["Tone One", "Tone Two", "Gone"];

/** The journey's library: two real files and one missing, in a playlist called Journey. */
function writeLibrary(dir: string): string {
  const music = path.join(dir, "music");
  mkdirSync(music, { recursive: true });
  const rows = NAMES.map((name, index) => {
    const file = path.join(music, `${index}.mp3`);
    if (name !== "Gone") copyFileSync(TONE, file);
    const location = "file://localhost/" + file.replace(/\\/g, "/").replace(/^\/+/, "");
    return (
      `<TRACK TrackID="${index + 1}" Name="${name}" Artist="Artist ${index + 1}" Genre="House" Tonality="8A" ` +
      `AverageBpm="124.00" Year="2020" TotalTime="300" Location="${location}"/>`
    );
  });
  const keys = NAMES.map((_, index) => `<TRACK Key="${index + 1}"/>`).join("");
  const xml = path.join(dir, "collection.xml");
  writeFileSync(
    xml,
    `<?xml version="1.0" encoding="UTF-8"?>
<DJ_PLAYLISTS Version="1.0.0">
  <COLLECTION Entries="${NAMES.length}">
${rows.join("\n")}
  </COLLECTION>
  <PLAYLISTS>
    <NODE Type="0" Name="ROOT" Count="1">
      <NODE Name="Journey" Type="1" KeyType="0" Entries="${NAMES.length}">${keys}</NODE>
    </NODE>
  </PLAYLISTS>
</DJ_PLAYLISTS>
`,
    "utf-8",
  );
  return xml;
}

function launch(userDataDir: string, cuepointHome: string): Promise<ElectronApplication> {
  const env = {
    ...process.env,
    NODE_ENV: "production",
    CUEPOINT_HOME: cuepointHome,
    CUEPOINT_BEATPORT_FIXTURE: BEATPORT,
    // Signed in by the environment, so Match reads "Match ticked playlists".
    BEATPORT_ACCESS_TOKEN: "e2e-fixture-token",
  } as Record<string, string>;
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.CUEPOINT_SKIP_BEATPORT;
  return launchElectron({ cwd: DESKTOP_ROOT, args: [".", `--user-data-dir=${userDataDir}`], env });
}

/** What a bar holds: each visible button against the bar and the window, and the bar's own spill. */
async function measure(win: Page) {
  // A pointer resting over a scroller changes computed styles.
  await win.mouse.move(0, 0);
  return win.evaluate(() => {
    const out: { bars: number; problems: string[]; buttons: string[] } = { bars: 0, problems: [], buttons: [] };
    // A quiet button at a bar's end hangs out past it by its padding and frame (Button.css, Q1).
    const hang = 2 * parseFloat(getComputedStyle(document.documentElement).fontSize || "16");
    for (const bar of document.querySelectorAll<HTMLElement>(".cp-toolbar")) {
      const box = bar.getBoundingClientRect();
      if (box.width <= 1 || box.height <= 1 || getComputedStyle(bar).visibility === "hidden") continue;
      if (!bar.offsetParent && getComputedStyle(bar).position !== "fixed") continue;
      out.bars += 1;
      const label = `${bar.className.split(" ").slice(0, 2).join(".")}`;
      if (bar.scrollWidth > bar.clientWidth + 1) {
        out.problems.push(`${label}: scrollWidth ${bar.scrollWidth} > clientWidth ${bar.clientWidth}`);
      }
      for (const button of bar.querySelectorAll<HTMLElement>("button")) {
        const rect = button.getBoundingClientRect();
        if (rect.width <= 1 || rect.height <= 1 || getComputedStyle(button).visibility === "hidden") continue;
        const name = (button.getAttribute("aria-label") ?? button.textContent ?? "").trim().slice(0, 32);
        out.buttons.push(`${label} > ${name}`);
        if (rect.left < box.left - hang || rect.right > box.right + hang) {
          out.problems.push(`${label} > "${name}" is outside its bar (${Math.round(rect.left)}-${Math.round(rect.right)} vs ${Math.round(box.left)}-${Math.round(box.right)})`);
        }
        if (rect.left < 0 || rect.right > window.innerWidth) {
          out.problems.push(`${label} > "${name}" is outside the window (${Math.round(rect.left)}-${Math.round(rect.right)} of ${window.innerWidth})`);
        }
        if (button.scrollWidth > button.clientWidth + 1) {
          out.problems.push(`${label} > "${name}" is cut (scrollWidth ${button.scrollWidth} > ${button.clientWidth})`);
        }
      }
    }
    return out;
  });
}

async function openPage(win: Page, link: string, heading: string) {
  await win.getByRole("navigation", { name: /main navigation/i }).getByRole("link", { name: link, exact: true }).click();
  await expect(win.getByRole("heading", { name: heading, level: 1 })).toBeVisible({ timeout: 30_000 });
  await expect(win.locator("main.app-main .cp-loading:visible")).toHaveCount(0, { timeout: 30_000 });
  // Details stays open wherever it is offered.
  const open = win.getByRole("button", { name: "Track details", exact: true });
  if ((await open.count()) > 0 && (await open.first().isVisible())) await open.first().click();
}

test.describe("toolbars fit at 1280 x 800 with Details open (R2 A)", () => {
  test.describe.configure({ timeout: 300_000 });

  let userDataDir: string;
  let cuepointHome: string;
  let workspace: string;

  test.beforeEach(() => {
    userDataDir = mkdtempSync(path.join(tmpdir(), "cuepoint-e2e-"));
    cuepointHome = mkdtempSync(path.join(tmpdir(), "cuepoint-home-"));
    workspace = mkdtempSync(path.join(tmpdir(), "cuepoint-fits-"));
  });

  test.afterEach(() => {
    for (const dir of [userDataDir, cuepointHome, workspace]) rmSync(dir, { recursive: true, force: true });
  });

  test("Clean (the playlists and a review), the Library and Discover hold every button", async () => {
    const app = await launch(userDataDir, cuepointHome);
    try {
      const win = await app.firstWindow({ timeout: 60_000 });
      await win.evaluate(() => (localStorage.setItem("cuepoint-onboarding-complete", "1"), localStorage.setItem("cuepoint-phase14-note-seen", "1")));
      await win.reload();
      await win.locator("main.app-main .screen:visible").waitFor({ timeout: 30_000 });
      await waitForEngine(win);
      const started = await win.evaluate((file) => window.cuepoint!.startLibraryImport!({ xml_path: file }), writeLibrary(workspace));
      await expect
        .poll(async () => (await win.evaluate((id) => window.cuepoint!.getJob!(id), started.job_id))!.state, { timeout: 90_000 })
        .toBe("succeeded");
      await win.reload();
      await win.locator("main.app-main .screen:visible").waitFor({ timeout: 30_000 });
      await setInnerSize(app, win, { width: 1280, height: 800 });

      const failures: string[] = [];
      const check = async (where: string, expectBars: boolean) => {
        const result = await measure(win);
        console.log(`${where}: ${result.bars} bars, ${result.buttons.length} buttons`);
        if (expectBars) expect(result.bars, `${where} has a toolbar`).toBeGreaterThan(0);
        failures.push(...result.problems.map((problem) => `${where}: ${problem}`));
      };

      await openPage(win, "Library", "Library");
      await expect(win.getByRole("grid", { name: "Library tracks" })).toBeVisible({ timeout: 30_000 });
      await check("Library", true);

      await openPage(win, "Clean", "Clean");
      const journey = win.getByRole("row").filter({ hasText: "Journey" });
      await expect(journey).toHaveAttribute("data-status", "not_matched", { timeout: 30_000 });
      // Match opens on the playlists when nothing waits: the first row is the step bar, the second the search and Match.
      await win.getByRole("checkbox", { name: "Match Journey" }).check();
      const match = win.getByRole("button", { name: "Match ticked playlists" });
      await expect(match).toBeVisible();
      await check("Clean, the playlists", true);
      const matchBox = await match.boundingBox();
      expect(matchBox, "the main button is drawn").not.toBeNull();
      expect(matchBox!.x + matchBox!.width).toBeLessThanOrEqual(1280);

      await match.click();
      const review = win.getByRole("region", { name: "Review Journey" });
      await expect(review).toBeVisible({ timeout: 90_000 });
      await expect(review.getByRole("table")).toBeVisible();
      await expect(win.getByRole("button", { name: /^Sync to files/ })).toBeVisible({ timeout: 30_000 });
      await check("Clean, a review", true);

      // Keys: the tracks bar folds its buttons into "•••" when its count is cut, so it never wraps.
      await openPage(win, "Keys", "Keys");
      const keysBar = win.getByRole("toolbar", { name: "Track list" });
      await expect(keysBar).toBeVisible({ timeout: 30_000 });
      await check("Keys", true);
      const barHeight = await keysBar.evaluate((el) => ({
        height: el.getBoundingClientRect().height,
        one: parseFloat(getComputedStyle(el).minHeight) || 0,
        wrap: getComputedStyle(el).flexWrap,
      }));
      expect(barHeight.wrap, "the Keys tracks bar does not wrap").toBe("nowrap");
      expect(barHeight.height, "the Keys tracks bar is one line").toBeLessThan(barHeight.one * 1.5);

      await openPage(win, "Discover", "Discover");
      await check("Discover", false);

      expect(failures).toEqual([]);
    } finally {
      await app.close();
    }
  });
});
