/**
 * Whether a library location is a file on this computer, and not an address mpv would fetch (K4).
 *
 * A Rekordbox file from someone else can name `https://`, `ytdl://`, `av://` or `edl://` locations,
 * and the importer keeps them as file paths. Handed to mpv they would be fetched (exposing the
 * user's IP address, or reaching a device on their network). Only an absolute local path is played:
 * a POSIX one (`/music/a.mp3`), a Windows drive path (`C:\music\a.mp3` or `C:/music/a.mp3`), or a
 * network share (`\\server\share\a.mp3`, `\\?\C:\...`). Anything else, including any other
 * `scheme:` form mpv knows, is refused.
 */

const WINDOWS_DRIVE = /^[A-Za-z]:[\\/]/;

export function isLocalFilePath(location: string): boolean {
  return location.startsWith("/") || location.startsWith("\\\\") || WINDOWS_DRIVE.test(location);
}
