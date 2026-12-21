import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it, vi } from "vitest";

import { APP_USER_MODEL_ID, applyAppUserModelId } from "./appUserModelId";

const here = path.dirname(fileURLToPath(import.meta.url));
const pkg = JSON.parse(fs.readFileSync(path.join(here, "..", "package.json"), "utf-8")) as { build: { appId: string } };

describe("the Windows taskbar identity (V2)", () => {
  it("is the installer's app id, so a pinned shortcut and the window are one button", () => {
    expect(APP_USER_MODEL_ID).toBe(pkg.build.appId);
  });

  it("is set on Windows and nowhere else", () => {
    const app = { setAppUserModelId: vi.fn() };
    applyAppUserModelId(app, "darwin");
    applyAppUserModelId(app, "linux");
    expect(app.setAppUserModelId).not.toHaveBeenCalled();
    applyAppUserModelId(app, "win32");
    expect(app.setAppUserModelId).toHaveBeenCalledWith("com.cuepoint.desktop");
  });
});
