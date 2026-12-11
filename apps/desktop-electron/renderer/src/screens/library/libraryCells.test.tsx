/**
 * The marker on an edited value, and the Key cell (LIB-9, DEC-201).
 *
 * The marker is a letter or a dot, which means nothing until someone says so.
 * It says so on hover, in words, through `Hint`; it is not a Tab stop.
 */
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { LibraryTrackRow } from "../../api/cuepointBridge.types";
import { OverriddenValue } from "./libraryCells";

function row(overrides: Partial<LibraryTrackRow> = {}): LibraryTrackRow {
  return {
    id: 1,
    rekordbox_track_id: "1",
    title: "Strobe",
    artist: "deadmau5",
    remixer: null,
    album: null,
    label: null,
    genre: null,
    key: "8A",
    bpm: 128,
    year: null,
    duration_seconds: 300,
    rating: null,
    play_count: null,
    colour: null,
    date_added: null,
    comment: null,
    bitrate: null,
    file_path: "/m/1.mp3",
    effective_rating: null,
    rating_source: null,
    favorite: false,
    ...overrides,
  };
}

describe("the edited-value marker", () => {
  const typed = row({
    overridden: ["bpm"],
    effective_bpm: 126,
    override_sources: { bpm: "cuepoint" },
  });

  it("is not a Tab stop, and its words are in the cell's own text for a reader", async () => {
    render(
      <div>
        <OverriddenValue row={typed} field="bpm" />
        <button type="button">next</button>
      </div>,
    );

    const marker = screen.getByRole("img", { name: "BPM typed by you. In Rekordbox it is 128." });
    expect(marker).toHaveAttribute("tabindex", "-1");

    await userEvent.tab();
    expect(screen.getByRole("button", { name: "next" })).toHaveFocus();
  });

  it("keeps Enter and F10 to itself when it has focus", () => {
    const seen = vi.fn();
    render(
      <div onKeyDown={seen}>
        <OverriddenValue row={typed} field="bpm" />
      </div>,
    );
    const marker = screen.getByRole("img");
    fireEvent.keyDown(marker, { key: "Enter" });
    fireEvent.keyDown(marker, { key: "F10" });
    expect(seen).not.toHaveBeenCalled();
    fireEvent.keyDown(marker, { key: "ArrowDown" });
    expect(seen).toHaveBeenCalledTimes(1);
  });

  it("says it on hover too, through the title", () => {
    render(<OverriddenValue row={typed} field="bpm" />);
    expect(screen.getByRole("img")).toHaveAttribute("title", "BPM typed by you. In Rekordbox it is 128.");
  });

  it("says a value from Beatport came from Beatport", () => {
    const applied = row({
      overridden: ["genre"],
      effective_genre: "Techno",
      override_sources: { genre: "beatport" },
    });
    render(<OverriddenValue row={applied} field="genre" />);

    // M36: the pixel "B" glyph, not a smooth letter.
    const mark = screen.getByRole("img", { name: "Genre applied from Beatport. In Rekordbox it is not set." });
    expect(mark.querySelector('.cp-pixel-icon')).not.toBeNull();
    expect(mark).not.toHaveTextContent("B");
    expect(screen.getByRole("img", { name: /Genre applied from Beatport/ })).toHaveAttribute(
      "title",
      "Genre applied from Beatport. In Rekordbox it is not set.",
    );
  });
});

describe("a long value ends in an ellipsis (C64)", () => {
  it("draws a plain value in the table's cut-off box, which ends in … and shows in full in the hint", () => {
    const long = "Techno (Peak Time / Driving)";
    render(<OverriddenValue row={row({ effective_genre: long, overridden: [] })} field="genre" />);
    const text = screen.getByText(long);
    expect(text).toHaveClass("track-table__cell-text");
    expect(text).toHaveAttribute("data-cut-hint");
  });

  it("does the same for an edited value, beside its marker", () => {
    const applied = row({ overridden: ["genre"], effective_genre: "Melodic House & Techno", override_sources: { genre: "beatport" } });
    render(<OverriddenValue row={applied} field="genre" />);
    expect(screen.getByText("Melodic House & Techno")).toHaveClass("track-table__cell-text");
  });
});

describe("the Key cell", () => {
  it("is a dash when no Beatport key is known", () => {
    const { container } = render(<OverriddenValue row={row({ effective_key: null })} field="key" />);
    expect(container).toHaveTextContent("—");
    expect(container.querySelector(".key-chip")).toBeNull();
  });

  it("draws a key as a chip named for the key, marked or not", () => {
    const { container } = render(<OverriddenValue row={row({ effective_key: "8A", overridden: [] })} field="key" />);
    const chip = container.querySelector(".key-chip--8A");
    expect(chip).toHaveTextContent("8A");
    expect(chip).toHaveAttribute("data-hint", "A minor");
  });

  it("keeps the chip inside the marked cell too", () => {
    const { container } = render(
      <OverriddenValue
        row={row({ effective_key: "9A", overridden: ["key"], override_sources: { key: "cuepoint" } })}
        field="key"
      />,
    );
    expect(container.querySelector(".library-cell__overridden .key-chip--9A")).toHaveTextContent("9A");
  });

  it("draws other fields as plain text", () => {
    const { container } = render(<OverriddenValue row={row({ bpm: 128 })} field="bpm" />);
    expect(container.querySelector(".key-chip")).toBeNull();
  });

  it("carries no marker for a key that came from Beatport", () => {
    const { container } = render(
      <OverriddenValue
        row={row({ effective_key: "8A", key_source: "beatport", overridden: [] })}
        field="key"
      />,
    );
    expect(container).toHaveTextContent("8A");
    expect(screen.queryByRole("img")).toBeNull();
  });

  it("marks where the key came from on its chip (E1/K1): a check for Beatport's and yours, a ? for the file's", () => {
    const { container, rerender } = render(
      <OverriddenValue row={row({ effective_key: "8A", key_source: "beatport", overridden: [] })} field="key" />,
    );
    expect(container.querySelector('.key-chip__mark [data-icon="check"]')).not.toBeNull();
    expect(container.querySelector(".key-chip")).toHaveAttribute("data-hint", "A minor · checked on Beatport");
    rerender(
      <OverriddenValue row={row({ effective_key: "8A", key_source: "file", overridden: [] })} field="key" />,
    );
    expect(container.querySelector(".key-chip__mark")).toHaveTextContent("?");
    expect(container.querySelector(".key-chip")).toHaveAttribute(
      "data-hint",
      "A minor · from your file, not checked on Beatport yet",
    );
    // A file's key is not an edit: no marker beside the chip.
    expect(screen.queryByRole("img")).toBeNull();
    rerender(
      <OverriddenValue
        row={row({ effective_key: "9A", key_source: "yours", overridden: ["key"], override_sources: { key: "cuepoint" } })}
        field="key"
      />,
    );
    expect(container.querySelector('.key-chip__mark [data-icon="check"]')).not.toBeNull();
  });

  it("leaves a key with no source unmarked, as before", () => {
    const { container } = render(<OverriddenValue row={row({ effective_key: "8A", overridden: [] })} field="key" />);
    expect(container.querySelector(".key-chip__mark")).toBeNull();
  });

  it("marks the user's own key as theirs, and not as Beatport's", () => {
    render(
      <OverriddenValue
        row={row({
          effective_key: "9A",
          key_source: "yours",
          overridden: ["key"],
          override_sources: { key: "cuepoint" },
        })}
        field="key"
      />,
    );
    expect(screen.getByRole("img")).toHaveAttribute(
      "title",
      "Key typed by you. CuePoint uses Beatport's key, not Rekordbox's.",
    );
    expect(screen.getByRole("img")).not.toHaveTextContent("B");
    expect(screen.getByRole("img").querySelector(".cp-pixel-icon")).toBeNull();
  });
});
