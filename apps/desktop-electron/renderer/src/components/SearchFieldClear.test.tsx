/**
 * A4: the search field's "Clear search" × is drawn only while there is text. Pressing it
 * (Tab to it, Enter) empties the field, the × unmounts with focus on it, and focus falls to
 * <body> instead of going back to the field the user wants to type in again.
 */
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";

import { SearchField } from "./SearchField";
import { SelectionBar } from "./SelectionBar";

function Harness() {
  const [value, setValue] = useState("");
  return <SearchField thing="tracks" label="Search" value={value} onValueChange={setValue} />;
}

describe("A4: focus after Clear search", () => {
  it("puts focus back in the field after the × is pressed from the keyboard", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const box = screen.getByRole("searchbox", { name: "Search" });
    await user.type(box, "daft");
    await user.tab();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Clear search" }));
    await user.keyboard("{Enter}");
    expect(box).toHaveValue("");
    expect(document.activeElement).toBe(box);
  });
});


function BarHarness() {
  const [count, setCount] = useState(3);
  return (
    <div>
      <button type="button">Row</button>
      <SelectionBar count={count} onClear={() => setCount(0)} />
    </div>
  );
}

describe("A4 sibling: focus after Clear selection", () => {
  it("does not drop focus to <body> when the bar's × removes the bar", async () => {
    const user = userEvent.setup();
    render(<BarHarness />);
    const clear = screen.getByRole("button", { name: "Clear selection" });
    clear.focus();
    await user.keyboard("{Enter}");
    expect(screen.queryByRole("button", { name: "Clear selection" })).toBeNull();
    expect(document.activeElement).not.toBe(document.body);
  });
});

function Pages({ withOwn }: { withOwn: boolean }) {
  const [count, setCount] = useState(3);
  return (
    <main>
      {/* Another page, kept alive and hidden. */}
      <div style={{ display: "none" }}>
        <button type="button" data-select-all="">
          Select all
        </button>
        <div role="grid" tabIndex={0} aria-label="Hidden table" />
      </div>
      <div>
        <div>
          <button type="button">Row</button>
          <SelectionBar count={count} onClear={() => setCount(0)} />
        </div>
        {withOwn && <div role="grid" tabIndex={0} aria-label="This table" />}
      </div>
    </main>
  );
}

describe("A4: Clear selection with another page's table hidden", () => {
  it.each([
    [false, "button", "Row"],
    [true, "grid", "This table"],
  ])("stays on the shown page (own table: %s)", async (withOwn, role, name) => {
    const user = userEvent.setup();
    render(<Pages withOwn={withOwn} />);
    screen.getByRole("button", { name: "Clear selection" }).focus();
    await user.keyboard("{Enter}");
    expect(document.activeElement).toBe(screen.getByRole(role, { name }));
  });
});
