import { useState } from "react";
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ToastProvider } from "../components";
import { ResetToDefaults } from "./ResetToDefaults";

function Harness() {
  const [changed, setChanged] = useState(true);
  return (
    <ToastProvider>
      <ResetToDefaults
        section="Appearance"
        atDefaults={!changed}
        onReset={() => {
          setChanged(false);
          return () => setChanged(true);
        }}
      />
    </ToastProvider>
  );
}

describe("ResetToDefaults focus (A3)", () => {
  it("moves focus to the notification's Undo as the button goes away", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    screen.getByRole("button", { name: "Reset to defaults" }).focus();
    await user.keyboard("{Enter}");
    expect(screen.queryByRole("button", { name: "Reset to defaults" })).toBeNull();
    expect(document.activeElement).toBe(await screen.findByRole("button", { name: "Undo" }));
  });
});
