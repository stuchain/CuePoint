/** Whose key a track's key is (the engine's `key_source`). */
export type KeySource = "beatport" | "yours" | "file";

/** What each source means, in words: the chip's hint and label, the legend's wording. */
export const KEY_SOURCE_WORDS: Record<KeySource, string> = {
  beatport: "checked on Beatport",
  yours: "set by you",
  file: "from your file, not checked on Beatport yet",
};
