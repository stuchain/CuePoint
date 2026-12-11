import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { WordsDialog } from "./WordsDialog";
import { GUIDE_WORDS, wordsForStep } from "./words";

describe("Words CuePoint uses", () => {
  it("lists every word of the guide's cards, and the extra ones", () => {
    render(<WordsDialog open onClose={vi.fn()} />);
    const dialog = screen.getByRole("dialog", { name: "Words CuePoint uses" });
    for (const word of ["Rekordbox file", "Beatport sign-in", "Match", "To check", "Confirmed", "Sync", "Reload Tag"]) {
      expect(dialog).toHaveTextContent(word);
    }
    for (const word of ["Key", "Set", "Collection", "Dig", "Wantlist"]) {
      expect(screen.getByText(word, { selector: "dt" })).toBeInTheDocument();
    }
    expect(screen.getAllByRole("term")).toHaveLength(GUIDE_WORDS.length);
  });

  it("defines Collection as CuePoint's own list, not Rekordbox's", () => {
    expect(GUIDE_WORDS.find((word) => word.term === "Collection")?.def).toBe(
      "Your own list of tracks in CuePoint. Not Rekordbox's Collection, which is every track.",
    );
  });
});

describe("the word cards", () => {
  it("are one per step, two on step 4, from the same list", () => {
    expect([1, 2, 3, 4, 5, 6].map((step) => wordsForStep(step).map((word) => word.term))).toEqual([
      ["Rekordbox file"],
      ["Beatport sign-in"],
      ["Match"],
      ["To check", "Confirmed"],
      ["Sync"],
      ["Reload Tag"],
    ]);
  });
});
