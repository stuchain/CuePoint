/**
 * The first run (PAGES-11, DEC-323): a fresh install shows the Get started panel, its Choose the
 * file button reaches the Library's import, and Hide leaves the sidebar entry: the next launch of
 * the same profile does not open it by itself.
 *
 * Each launch gets its own `--user-data-dir` and `CUEPOINT_HOME`, so a run
 * never reads or writes the real CuePoint library. The native file chooser is
 * not clickable from here, so the main process's dialog is replaced with one
 * that counts how often it was asked.
 */
import {
  test,
  expect,
  type ElectronApplication,
  type Page,
} from "@playwright/test";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { waitForEngine } from "./engineReady";
import { launchElectron } from "./support/launchApp";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const DESKTOP_ROOT = path.resolve(__dirname, "..");

function launch(userDataDir: string, cuepointHome: string): Promise<ElectronApplication> {
  const env = {
    ...process.env,
    NODE_ENV: "production",
    CUEPOINT_HOME: cuepointHome,
  } as Record<string, string>;
  delete env.ELECTRON_RUN_AS_NODE;
  return launchElectron({ cwd: DESKTOP_ROOT, args: [".", `--user-data-dir=${userDataDir}`], env });
}

async function firstWindow(app: ElectronApplication): Promise<Page> {
  const window = await app.firstWindow({ timeout: 60_000 });
  await window.locator("main.app-main .screen:visible").waitFor({ timeout: 30_000 });
  await waitForEngine(window);
  return window;
}

/** Replace the file chooser with one that answers "cancelled" and counts the asks. */
async function countFileChoices(app: ElectronApplication): Promise<void> {
  await app.evaluate(({ dialog }) => {
    const counter = globalThis as unknown as { __fileChoices: number };
    counter.__fileChoices = 0;
    dialog.showOpenDialog = (async () => {
      counter.__fileChoices += 1;
      return { canceled: true, filePaths: [] };
    }) as typeof dialog.showOpenDialog;
  });
}

const fileChoices = (app: ElectronApplication) =>
  app.evaluate(() => (globalThis as unknown as { __fileChoices: number }).__fileChoices);

test.describe("The first-run guide (PAGES-11)", () => {
  let userDataDir: string;
  let cuepointHome: string;

  test.beforeEach(() => {
    userDataDir = mkdtempSync(path.join(tmpdir(), "cuepoint-e2e-"));
    cuepointHome = mkdtempSync(path.join(tmpdir(), "cuepoint-home-"));
  });

  test.afterEach(() => {
    for (const dir of [userDataDir, cuepointHome]) rmSync(dir, { recursive: true, force: true });
  });

  test("a fresh install shows the panel, its import reaches the Library, and a hidden panel stays hidden", async () => {
    const first = await launch(userDataDir, cuepointHome);
    try {
      const window = await firstWindow(first);
      await countFileChoices(first);

      const guide = window.getByRole("complementary", { name: "Get started" });
      await expect(guide).toBeVisible();
      await expect(guide.getByText("0 of 6")).toBeVisible();

      await guide.getByRole("button", { name: "Choose the file…" }).click();
      await expect.poll(() => fileChoices(first)).toBe(1);
      await expect(window.getByRole("heading", { name: "Library", level: 1 })).toBeVisible();
      // The panel stays: it ticks by itself when the import is done.
      await expect(guide).toBeVisible();

      await guide.getByRole("button", { name: "Hide" }).click();
      await expect(guide).toHaveCount(0);
      await expect(window.getByRole("button", { name: /^Get started, 0 of 6 done$/ })).toBeVisible();
    } finally {
      await first.close();
    }

    // The second launch of the same profile: it stays hidden, and the sidebar entry brings it back.
    const second = await launch(userDataDir, cuepointHome);
    try {
      const window = await firstWindow(second);
      await expect(window.getByRole("complementary", { name: "Get started" })).toHaveCount(0);
      await expect(window.getByRole("dialog")).toHaveCount(0);
      await window.getByRole("button", { name: /^Get started, 0 of 6 done$/ }).click();
      await expect(window.getByRole("complementary", { name: "Get started" })).toBeVisible();
    } finally {
      await second.close();
    }
  });

  test("the empty Library has its Import button and a plain empty state", async () => {
    const app = await launch(userDataDir, cuepointHome);
    try {
      const window = await firstWindow(app);
      await window.getByRole("complementary", { name: "Get started" }).getByRole("button", { name: "Hide" }).click();
      await expect(window.getByText("No library yet")).toBeVisible();
      await expect(window.getByRole("button", { name: "Import a Rekordbox file…" })).toHaveCount(2);
    } finally {
      await app.close();
    }
  });
});
