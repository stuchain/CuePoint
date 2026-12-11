import { afterEach, describe, expect, it } from "vitest";
import { act, render, screen } from "@testing-library/react";

import { CAMELOT_CODES } from "./camelot";
import { resetKeyNotationForTests, saveKeyNotation } from "./keyNotationSetting";
import { KeyChip } from "./KeyChip";
import chipCssRaw from "./KeyChip.css?raw";
import wheelCssRaw from "./WheelButton.css?raw";

// A Windows checkout gives the stylesheet CRLF line endings.
const chipCss = chipCssRaw.replace(/\r\n/g, "\n");
const wheelCss = wheelCssRaw.replace(/\r\n/g, "\n");

describe("a key chip", () => {
  it("writes the Camelot code and names the key in its app hint (data-hint)", () => {
    render(<KeyChip value="8A" />);
    const chip = screen.getByText("8A");
    expect(chip).toHaveAttribute("data-hint", "A minor");
    expect(chip).toHaveClass("key-chip", "key-chip--8A", "cp-data");
  });

  it("has a class for each key", () => {
    render(<KeyChip value="12B" />);
    expect(screen.getByText("12B")).toHaveClass("key-chip--12B");
  });

  it("writes the classic spelling as the code", () => {
    render(<KeyChip value="Am" />);
    expect(screen.getByText("8A")).toHaveClass("key-chip--8A");
    expect(screen.queryByText("Am")).toBeNull();
  });

  it("draws text that is not a key as plain text, with no chip", () => {
    render(<KeyChip value="loud" />);
    const plain = screen.getByText("loud");
    expect(plain).not.toHaveClass("key-chip");
    expect(plain).not.toHaveAttribute("data-hint");
  });

  it("draws no key as a dash (DEC-201)", () => {
    const { rerender } = render(<KeyChip value={null} />);
    expect(screen.getByText("—")).not.toHaveClass("key-chip");
    rerender(<KeyChip value="  " />);
    expect(screen.getByText("—")).toBeInTheDocument();
  });

  it("carries no inline style, so a table of them stays cheap", () => {
    render(<KeyChip value="3B" />);
    expect(screen.getByText("3B")).not.toHaveAttribute("style");
  });
});

describe("where a key came from (E1/K1, DEC-323)", () => {
  it("marks a Beatport key with a check, said in words in the hint", () => {
    render(<KeyChip value="8A" source="beatport" />);
    const chip = screen.getByText("8A");
    const mark = chip.querySelector(".key-chip__mark")!;
    expect(mark.querySelector('[data-icon="check"]')).not.toBeNull();
    expect(mark).toHaveAttribute("aria-hidden", "true");
    expect(mark).toHaveClass("key-chip__mark--checked");
    expect(chip).toHaveAttribute("data-hint", "A minor · checked on Beatport");
    // A plain span is not named by aria-label: the words are visually hidden text inside the chip.
    expect(chip).not.toHaveAttribute("aria-label");
    expect(chip.querySelector(".cp-visually-hidden")).toHaveTextContent(", checked on Beatport");
    expect(chip).toHaveTextContent("8A, checked on Beatport");
  });

  it("marks the user's own key with a check too: yours counts as checked", () => {
    render(<KeyChip value="9A" source="yours" />);
    const chip = screen.getByText("9A");
    expect(chip.querySelector('.key-chip__mark [data-icon="check"]')).not.toBeNull();
    expect(chip).toHaveAttribute("data-hint", "E minor · set by you");
    expect(chip).toHaveTextContent("9A, set by you");
  });

  it("marks a file's key with a question mark, muted, and says it is not checked", () => {
    render(<KeyChip value="8A" source="file" />);
    const chip = screen.getByText("8A");
    const mark = chip.querySelector(".key-chip__mark")!;
    expect(mark).toHaveTextContent("?");
    expect(mark).toHaveAttribute("aria-hidden", "true");
    expect(mark).toHaveClass("key-chip__mark--file");
    expect(chip).toHaveAttribute("data-hint", "A minor · from your file, not checked on Beatport yet");
    expect(chip).toHaveTextContent(", from your file, not checked on Beatport yet");
  });

  it("draws no mark with no source, so code-only chips stay as they were", () => {
    const { rerender } = render(<KeyChip value="8A" />);
    expect(screen.getByText("8A").querySelector(".key-chip__mark")).toBeNull();
    expect(screen.getByText("8A")).toHaveAttribute("data-hint", "A minor");
    expect(screen.getByText("8A").querySelector(".cp-visually-hidden")).toBeNull();
    rerender(<KeyChip value="8A" source={null} />);
    expect(screen.getByText("8A").querySelector(".key-chip__mark")).toBeNull();
  });

  it("marks nothing where there is no key, and keeps the mark beside the written notation", () => {
    const { rerender } = render(<KeyChip value={null} source="file" />);
    expect(screen.getByText("—")).toBeInTheDocument();
    expect(document.querySelector(".key-chip__mark")).toBeNull();
    rerender(<KeyChip value="loud" source="file" />);
    expect(document.querySelector(".key-chip__mark")).toBeNull();
  });

  it("uses existing colour tokens only for the marks", () => {
    expect(chipCss).toMatch(/\.key-chip__mark--checked \{[^}]*color:\s*var\(--success-text\)/);
    expect(chipCss).toMatch(/\.key-chip__mark--file \{[^}]*color:\s*var\(--fg-muted\)/);
  });
});

describe("Keys written as (K1 to K3)", () => {
  afterEach(() => {
    localStorage.clear();
    delete document.documentElement.dataset.keyNotation;
    resetKeyNotationForTests();
  });

  it("writes the musical name in Musical, with the same colour class and hint", () => {
    saveKeyNotation("musical");
    render(<KeyChip value="8A" />);
    const chip = screen.getByText("Am");
    expect(chip).toHaveClass("key-chip", "key-chip--8A");
    expect(chip).toHaveAttribute("data-hint", "A minor");
    expect(screen.queryByText("8A")).toBeNull();
  });

  it("writes both, code first, in Both", () => {
    saveKeyNotation("both");
    render(<KeyChip value="Am" />);
    expect(screen.getByText("8A · Am")).toHaveClass("key-chip--8A");
  });

  it("follows a change at once, and leaves text that is not a key alone", () => {
    render(
      <>
        <KeyChip value="12B" />
        <KeyChip value="loud" />
      </>,
    );
    expect(screen.getByText("12B")).toBeInTheDocument();
    act(() => saveKeyNotation("musical"));
    expect(screen.getByText("E")).toHaveClass("key-chip--12B");
    expect(screen.getByText("loud")).toBeInTheDocument();
  });
});

describe("the chip stylesheet", () => {
  it("sets --key for each of the 24 keys", () => {
    for (const code of CAMELOT_CODES) {
      expect(chipCss).toContain(`.key-chip--${code} {\n  --key: var(--key-${code});`);
    }
  });

  it("turns chips into plain text when Colour keys is off", () => {
    expect(chipCss).toMatch(/:root\[data-key-colours="off"\] \.key-chip \{[^}]*color: inherit;[^}]*background: none;[^}]*padding: 0;/);
  });

  it("M3: the tint is the one chip fill token over the ground, not a literal percentage", () => {
    const rule = /\.key-chip \{([^}]*)\}/.exec(chipCss)![1]!;
    expect(rule).toMatch(/background:\s*color-mix\(in srgb, var\(--key\) var\(--chip-fill-mix\), var\(--chip-ground, transparent\)\)/);
    expect(chipCss).not.toMatch(/var\(--key\) \d+%/);
    expect(wheelCss).not.toMatch(/var\(--key\) \d+%/);
  });

  it("M3: every chip is at least as wide as 12A, one weight and one face, so a Key column is not ragged", () => {
    const rule = /\.key-chip \{([^}]*)\}/.exec(chipCss)![1]!;
    expect(rule).toMatch(/min-inline-size:\s*calc\(3ch \+ 2 \* var\(--key-chip-pad\)\)/);
    expect(rule).toMatch(/font-family:\s*var\(--font-data\)/);
    expect(rule).toMatch(/font-weight:\s*var\(--font-weight-semibold\)/);
  });

  it("M3/M335: a chip that is a button keeps the chip's size and fill; hover is a frame and open is a line, never a darker tint", () => {
    const button = /\.key-chip--button \{([^}]*)\}/.exec(wheelCss)![1]!;
    expect(button).not.toMatch(/font-size/);
    expect(button).not.toMatch(/background/);
    expect(wheelCss).toMatch(/\.key-chip--button:hover \{[^}]*box-shadow:\s*inset 0 0 0 var\(--hairline\) var\(--key\)/);
    expect(wheelCss).toMatch(/\.key-chip--button\[aria-expanded="true"\] \{[^}]*box-shadow/);
  });
});
