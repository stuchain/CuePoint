import { PixelIcon } from "../PixelIcon";
import type { KeySource } from "./keySourceWords";

/**
 * The small mark after a chip's code: a check for Beatport's or yours, a "?" for the file's.
 * Decoration only (aria-hidden); the chip's hint and label say it in words. The check is a pixel
 * icon, as every tick in the app is.
 */
export function KeyMark({ source }: { source: KeySource }) {
  return (
    <span className={`key-chip__mark key-chip__mark--${source === "file" ? "file" : "checked"}`} aria-hidden="true">
      {source === "file" ? "?" : <PixelIcon name="check" size="sm" />}
    </span>
  );
}
