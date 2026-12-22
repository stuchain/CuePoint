/**
 * A1: Escape in a search field inside a dialog should clear the field (SearchField's
 * documented behaviour), not close the whole dialog. Modal listens on window in the capture
 * phase, so it hears Escape before the field's own React handler.
 */
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { useState } from "react";

import { Modal } from "./Modal";
import { SearchField } from "./SearchField";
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

function Scope({ onSave }: { onSave: () => void }) {
  const [value, setValue] = useState("");
  return (
    <Modal open title="Scope" onClose={() => {}} primaryAction={{ label: "Save", onClick: onSave }}>
      <SearchField thing="artists" value={value} onValueChange={setValue} />
    </Modal>
  );
}

describe("A1: a field with text claims Escape only", () => {
  it("lets Enter press the dialog's main button, and keeps Tab inside", async () => {
    const onSave = vi.fn();
    const user = userEvent.setup();
    render(
      <>
        <Scope onSave={onSave} />
        <button type="button">Behind</button>
      </>,
    );
    await user.type(screen.getByRole("searchbox", { name: "Search artists" }), "daft{Enter}");
    expect(onSave).toHaveBeenCalledTimes(1);
    const dialog = screen.getByRole("dialog");
    for (let i = 0; i < 6; i += 1) {
      await user.tab();
      expect(dialog).toContainElement(document.activeElement as HTMLElement);
    }
  });
});
