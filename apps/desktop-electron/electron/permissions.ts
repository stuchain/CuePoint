/**
 * Which browser permissions the main window may use (hardening, L4).
 *
 * Electron's default for a window's session is to allow every permission request (camera,
 * notifications, geolocation, ...). CuePoint's page needs two: writing sanitised text to the
 * clipboard (the Copy buttons) and full screen (the party view). Everything else is denied, in
 * both the request handler and the check handler.
 */

/** The permissions the page may use. */
const ALLOWED: ReadonlySet<string> = new Set(["clipboard-sanitized-write", "fullscreen"]);

/** Whether the page may use this permission. */
export function permissionAllowed(permission: string): boolean {
  return ALLOWED.has(permission);
}

/** The slice of an Electron session this sets up, so a test can stand in for it. */
export interface PermissionSession {
  setPermissionRequestHandler(handler: (contents: unknown, permission: string, callback: (granted: boolean) => void) => void): void;
  setPermissionCheckHandler(handler: (contents: unknown, permission: string) => boolean): void;
}

/** Install the allowlist on a session. */
export function installPermissionHandlers(session: PermissionSession): void {
  session.setPermissionRequestHandler((_contents, permission, callback) => callback(permissionAllowed(permission)));
  session.setPermissionCheckHandler((_contents, permission) => permissionAllowed(permission));
}
