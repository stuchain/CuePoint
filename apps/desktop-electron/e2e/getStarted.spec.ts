/**
 * The Get started guide in the running app: a fresh install opens it in the right column, it ticks
 * from what really happened (an import, a Beatport sign-in, matches in the database), suggests a
 * playlist of a sensible size, and Hide leaves the sidebar's "Get started N/6" to bring it back.
 *
 * The native file chooser cannot be clicked from Playwright, so the import is started through the
 * bridge call the Library's button makes; the rest is the real panel. Beatport is the showcase
 * fixture's, so nothing leaves the machine, and the matches are seeded the way the showcase capture
 * seeds them. Each launch has its own `--user-data-dir` and `CUEPOINT_HOME`, and no localStorage:
 * a fresh install.
 */
import { test, expect, type ElectronApplication, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { existsSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { waitForEngine } from "./engineReady";
import { SEED_MATCHES_PY, buildShowcase, removeWritten, writeShowcase, type Written } from "./fixtures/showcase/showcase";
import { launchElectron } from "./support/launchApp";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const DESKTOP_ROOT = path.resolve(__dirname, "..");
const REPO_ROOT = path.resolve(DESKTOP_ROOT, "..", "..");

type Bridge = Record<string, any>;

function python(): string {
  if (process.env.CUEPOINT_PYTHON) return process.env.CUEPOINT_PYTHON;
  const local =
    process.platform === "win32"
      ? path.join(REPO_ROOT, ".venv", "Scripts", "python.exe")
      : path.join(REPO_ROOT, ".venv", "bin", "python");
  if (existsSync(local)) return local;
  return process.platform === "win32" ? "python" : "python3";
}

function launch(userDataDir: string, cuepointHome: string, fixture: string): Promise<ElectronApplication> {
  const env = {
    ...process.env,
    NODE_ENV: "production",
    CUEPOINT_HOME: cuepointHome,
    CUEPOINT_BEATPORT_FIXTURE: fixture,
  } as Record<string, string>;
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.CUEPOINT_SKIP_BEATPORT;
  delete env.BEATPORT_ACCESS_TOKEN;
  return launchElectron({ cwd: DESKTOP_ROOT, args: [".", `--user-data-dir=${userDataDir}`], env });
}

async function firstWindow(app: ElectronApplication): Promise<Page> {
  const window = await app.firstWindow({ timeout: 60_000 });
  await window.locator("main.app-main .screen:visible").waitFor({ timeout: 30_000 });
  await waitForEngine(window);
  return window;
}

async function finished(window: Page, jobId: string) {
  await expect
    .poll(async () => (await window.evaluate((id) => (window as never as Bridge).cuepoint.getJob(id), jobId)).state, {
      timeout: 120_000,
    })
    .toBe("succeeded");
}

async function idle(window: Page) {
  await expect
    .poll(async () => (await window.evaluate(() => (window as never as Bridge).cuepoint.listJobs({ state: "active" }))).active_count, {
      timeout: 120_000,
    })
    .toBe(0);
}

test.describe("The Get started guide", () => {
  test.describe.configure({ timeout: 300_000 });

  let userDataDir: string;
  let cuepointHome: string;
  let libraryDir: string;
  let written: Written | undefined;

  test.beforeEach(() => {
    userDataDir = mkdtempSync(path.join(tmpdir(), "cuepoint-e2e-"));
    cuepointHome = mkdtempSync(path.join(tmpdir(), "cuepoint-home-"));
    libraryDir = mkdtempSync(path.join(tmpdir(), "cuepoint-guide-library-"));
  });

  test.afterEach(() => {
    if (written) removeWritten(written);
    written = undefined;
    for (const dir of [userDataDir, cuepointHome, libraryDir]) rmSync(dir, { recursive: true, force: true });
  });

  test("opens on a fresh install, ticks from real state, and Hide leaves the sidebar entry", async () => {
    written = writeShowcase(libraryDir, buildShowcase(), { audioSeconds: 1 });
    const app = await launch(userDataDir, cuepointHome, written.beatportFixture);
    try {
      const window = await firstWindow(app);
      const guide = window.getByRole("complementary", { name: "Get started" });

      await test.step("a fresh install shows the guide, in Track details' place", async () => {
        await expect(guide).toBeVisible();
        await expect(guide.getByText("0 of 6")).toBeVisible();
        await expect(guide.getByRole("button", { name: "Choose the file…" })).toBeVisible();
        await expect(window.getByRole("complementary", { name: "Track details" })).toHaveCount(0);
        // The empty Library still has its Import button, and the plain empty state.
        await expect(window.getByRole("button", { name: "Import a Rekordbox file…" }).first()).toBeVisible();
      });

      await test.step("step 1 ticks when the file is imported", async () => {
        const started = await window.evaluate((xml) => (window as never as Bridge).cuepoint.startLibraryImport({ xml_path: xml }), written!.xml);
        await finished(window, started.job_id);
        await idle(window);
        await expect(guide.getByText("1 of 6")).toBeVisible({ timeout: 30_000 });
        await expect(guide.getByText(/\d+ tracks/).first()).toBeVisible();
      });

      await test.step("step 2 ticks once signed in", async () => {
        await window.evaluate(() => (window as never as Bridge).cuepoint.saveBeatportPastedToken("e2e-not-a-real-token"));
        await expect(guide.getByText("2 of 6")).toBeVisible({ timeout: 30_000 });
      });

      await test.step("step 3 suggests a playlist of 10 to 40 tracks", async () => {
        const counts = guide.getByText(/\d+ tracks, \d+ without a key/);
        await expect(counts).toBeVisible({ timeout: 30_000 });
        const said = (await counts.textContent()) ?? "";
        const tracks = Number(/(\d+) tracks/.exec(said)?.[1]);
        expect(tracks).toBeGreaterThanOrEqual(10);
        expect(tracks).toBeLessThanOrEqual(40);
        await expect(guide.getByRole("button", { name: "Match this playlist" })).toBeEnabled();
      });

      await test.step("step 3 ticks once a playlist has matches", async () => {
        execFileSync(python(), ["-c", SEED_MATCHES_PY, written!.seedPlan], {
          env: { ...process.env, CUEPOINT_HOME: cuepointHome, PYTHONPATH: path.join(REPO_ROOT, "src") },
          stdio: "inherit",
        });
        await window.reload();
        await window.locator("main.app-main .screen:visible").waitFor({ timeout: 30_000 });
        await waitForEngine(window);
        await expect(window.getByRole("complementary", { name: "Get started" }).getByText("3 of 6")).toBeVisible({ timeout: 30_000 });
      });

      await test.step("Hide gives Track details back, and the sidebar entry brings the guide again", async () => {
        const open = window.getByRole("complementary", { name: "Get started" });
        await open.getByRole("button", { name: "Hide" }).click();
        await expect(open).toHaveCount(0);

        const entry = window.getByRole("button", { name: /^Get started, \d of 6 done$/ });
        await expect(entry).toBeVisible();
        await expect(entry).toContainText(/Get started\s*3\/6/);
        // The sidebar stays expanded: its labels are on screen.
        await expect(window.getByRole("navigation", { name: "Main navigation" })).toHaveAttribute("data-collapsed", "false");

        await entry.click();
        await expect(window.getByRole("complementary", { name: "Get started" })).toBeVisible();
        await expect(window.getByRole("complementary", { name: "Get started" }).getByText("3 of 6")).toBeVisible();
      });
    } finally {
      await app.close();
    }
  });
});
