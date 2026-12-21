/**
 * A1: Escape in a search field inside a dialog should clear the field (SearchField's
 * documented behaviour), not close the whole dialog. Modal listens on window in the capture
 * phase, so it hears Escape before the field's own React handler.
 */
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ShortcutsDialog } from "./ShortcutsDialog";

describe("A1: Escape inside a dialog's field", () => {
  it("clears the Shortcuts search instead of closing the dialog", async () => {
    const onClose = vi.fn();
    const user = userEvent.setup();
    render(<ShortcutsDialog open onClose={onClose} />);
    const box = screen.getByRole("searchbox", { name: "Search" });
    await user.type(box, "volume");
    await user.keyboard("{Escape}");
    expect(onClose).not.toHaveBeenCalled();
    expect(box).toHaveValue("");
  });
});
