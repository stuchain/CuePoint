import { useState } from "react";
import { describe, expect, it } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ToastProvider } from "../components";
import { Card } from "../components/Card";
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
    const undo = await screen.findByRole("button", { name: "Undo" });
    await waitFor(() => expect(document.activeElement).toBe(undo));
  });
});

function CardHarness() {
  const [changed, setChanged] = useState(true);
  return (
    <ToastProvider>
      <Card
        title="Appearance"
        unit={
          <ResetToDefaults
            section="Appearance"
            atDefaults={!changed}
            onReset={() => {
              setChanged(false);
              return () => setChanged(true);
            }}
          />
        }
      >
        <p>Settings</p>
      </Card>
    </ToastProvider>
  );
}

describe("ResetToDefaults focus after Undo (A3)", () => {
  it("returns focus to the section's heading, not the page", async () => {
    const user = userEvent.setup();
    render(<CardHarness />);
    screen.getByRole("button", { name: "Reset to defaults" }).focus();
    await user.keyboard("{Enter}");
    const undo = await screen.findByRole("button", { name: "Undo" });
    await waitFor(() => expect(document.activeElement).toBe(undo));
    await user.keyboard("{Enter}");
    expect(document.activeElement).toBe(screen.getByRole("heading", { name: "Appearance" }));
  });
});
