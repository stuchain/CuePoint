import { describe, expect, it } from "vitest";

import { installPermissionHandlers, permissionAllowed, type PermissionSession } from "./permissions";

describe("the main window's permissions (L4)", () => {
  it("allows copying and full screen, and denies the rest", () => {
    expect(permissionAllowed("clipboard-sanitized-write")).toBe(true);
    expect(permissionAllowed("fullscreen")).toBe(true);
    for (const denied of ["media", "notifications", "geolocation", "clipboard-read", "midi", "openExternal", "hid", ""]) {
      expect(permissionAllowed(denied)).toBe(false);
    }
  });

  it("applies the same rule to the request and the check handler", () => {
    let request: Parameters<PermissionSession["setPermissionRequestHandler"]>[0] | null = null;
    let check: Parameters<PermissionSession["setPermissionCheckHandler"]>[0] | null = null;
    installPermissionHandlers({
      setPermissionRequestHandler: (handler) => (request = handler),
      setPermissionCheckHandler: (handler) => (check = handler),
    });
    const answers: boolean[] = [];
    request!(null, "media", (granted) => answers.push(granted));
    request!(null, "clipboard-sanitized-write", (granted) => answers.push(granted));
    expect(answers).toEqual([false, true]);
    expect(check!(null, "notifications")).toBe(false);
    expect(check!(null, "fullscreen")).toBe(true);
  });
});
