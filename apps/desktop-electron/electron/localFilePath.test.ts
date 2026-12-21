import { describe, expect, it } from "vitest";
import { isLocalFilePath } from "./localFilePath";

describe("isLocalFilePath (K4)", () => {
  it.each([
    "/music/a.mp3",
    "//server/share/a.mp3",
    "C:\\music\\a.mp3",
    "d:/music/a.mp3",
    "\\\\server\\share\\a.mp3",
    "\\\\?\\C:\\very\\long\\a.mp3",
  ])("plays %s", (location) => {
    expect(isLocalFilePath(location)).toBe(true);
  });

  it.each([
    "",
    "https://example.com/a.mp3",
    "http://192.168.0.1/a.mp3",
    "ytdl://abc",
    "av://lavfi:sine",
    "edl://a.mp3",
    "memory://x",
    "file:///music/a.mp3",
    "music/a.mp3",
    "a.mp3",
    "C:a.mp3",
  ])("refuses %j", (location) => {
    expect(isLocalFilePath(location)).toBe(false);
  });
});
