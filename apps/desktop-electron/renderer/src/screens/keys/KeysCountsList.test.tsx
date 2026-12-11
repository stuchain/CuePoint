/**
 * The Keys page's counts list shows the file's keys as a muted "N?" after the count (E1/K1, DEC-323).
 */
import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";

import type { KeyPopulationEntry } from "../../api/cuepointBridge.types";
import { KeysCountsList } from "./KeysCountsList";
import { fileCountsByCode, fileCountWords } from "./keysCounts";

function list(keys: KeyPopulationEntry[]) {
  return render(
    <KeysCountsList
      keys={keys}
      noKey={0}
      chosen={new Set()}
      noneChosen={false}
      lit={new Map()}
      mixKey={null}
      onPick={vi.fn()}
      onPickNone={vi.fn()}
    />,
  );
}

describe("the counts list and the file's keys", () => {
  it("writes 12 · 3? when 3 of a key's 12 tracks only have the file's key", () => {
    list([{ code: "8A", count: 12, file: 3 }]);
    const row = document.querySelector('[data-code="8A"]') as HTMLElement;
    const count = row.querySelector(".keys-counts__count") as HTMLElement;
    expect(count).toHaveTextContent("12 · 3?");
    expect(count.querySelector(".keys-counts__file")).toHaveTextContent("· 3?");
    expect(count.querySelector(".keys-counts__file")).toHaveAttribute("aria-hidden", "true");
  });

  it("says it in words for a screen reader, and keeps the plain count when none are the file's", () => {
    list([
      { code: "8A", count: 12, file: 3 },
      { code: "9A", count: 4, file: 0 },
      { code: "10A", count: 2 },
    ]);
    expect(screen.getByRole("button", { name: /^8A, .*12 tracks.*3 from your file/ })).toBeInTheDocument();
    for (const code of ["9A", "10A"]) {
      const row = document.querySelector(`[data-code="${code}"]`) as HTMLElement;
      expect(row.querySelector(".keys-counts__file")).toBeNull();
      expect(row.getAttribute("aria-label")).not.toMatch(/your file/);
    }
    expect(within(document.querySelector('[data-code="9A"]') as HTMLElement).getByText("4")).toBeInTheDocument();
  });
});

describe("the file counts as the page reads them", () => {
  it("maps only the keys that have some", () => {
    const found = fileCountsByCode([
      { code: "8A", count: 12, file: 3 },
      { code: "9A", count: 4, file: 0 },
      { code: "10A", count: 2 },
    ]);
    expect([...found]).toEqual([["8A", 3]]);
  });

  it("words a count", () => {
    expect(fileCountWords(1)).toBe("1 from your file");
    expect(fileCountWords(3)).toBe("3 from your file");
  });
});
