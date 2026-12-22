/**
 * A2: Alt+T (focusNewest) moves keyboard focus into a toast. Pressing its Undo or ×
 * removes the toast, and focus is never put back where it was: it falls to <body>, so a
 * keyboard user is thrown out of the table/field they were working in.
 */
import { describe, expect, it, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ToastProvider, useToast } from "./Toast";

let api: ReturnType<typeof useToast>;
function Grab() {
  api = useToast();
  return <button type="button">Row in the table</button>;
}

describe("A2: focus after a toast reached with Alt+T", () => {
  it.each(["Undo", "Close message"])("returns focus to where it was after pressing %s", async (name) => {
    const user = userEvent.setup();
    render(
      <ToastProvider>
        <Grab />
      </ToastProvider>,
    );
    const opener = screen.getByRole("button", { name: "Row in the table" });
    opener.focus();
    act(() => api.push("Removed 3 tracks.", "info", { label: "Undo", onClick: vi.fn() }));
    act(() => {
      api.focusNewest();
    });
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Undo" }));
    if (name === "Undo") await user.keyboard("{Enter}");
    else {
      screen.getByRole("button", { name }).focus();
      await user.keyboard("{Enter}");
    }
    expect(screen.queryByText("Removed 3 tracks.")).toBeNull();
    expect(document.activeElement).toBe(opener);
  });
});

describe("A2: an old origin is forgotten once focus has left the notifications", () => {
  it("does not jump back to it from a toast reached another way", async () => {
    const user = userEvent.setup();
    render(
      <ToastProvider>
        <Grab />
        <button type="button">Somewhere else</button>
      </ToastProvider>,
    );
    const opener = screen.getByRole("button", { name: "Row in the table" });
    opener.focus();
    act(() => api.push("Removed 3 tracks.", "info", { label: "Undo", onClick: vi.fn() }));
    act(() => {
      api.focusNewest();
    });
    act(() => screen.getByRole("button", { name: "Somewhere else" }).focus());
    act(() => screen.getByRole("button", { name: "Undo" }).focus());
    await user.keyboard("{Enter}");
    expect(document.activeElement).not.toBe(opener);
  });
});
