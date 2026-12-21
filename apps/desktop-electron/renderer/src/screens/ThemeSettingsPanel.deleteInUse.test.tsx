/**
 * Regression (F4): deleting the custom theme that is IN USE leaves the app painted in it.
 * ThemeContext.deleteCustomTheme deletes the stored theme first and only then asks
 * getStoredThemeId(), which no longer returns "custom:<id>" for a theme that is gone,
 * so the switch to the default theme never happens.
 */
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ToastProvider } from "../components";
import { NEO_DARK_EDITOR_COLORS, saveCustomTheme } from "../tokens/customThemes";
import { ScaleProvider } from "../tokens/ScaleContext";
import { ThemeProvider } from "../tokens/ThemeContext";
import { ThemeSettingsPanel } from "./ThemeSettingsPanel";

const MINE = {
  id: "mine",
  name: "Mine",
  colors: { ...NEO_DARK_EDITOR_COLORS, accentPrimary: "#ff00aa" },
  createdAt: "2026-01-01T00:00:00Z",
  updatedAt: "2026-01-01T00:00:00Z",
};

function renderPanel() {
  return render(
    <ThemeProvider>
      <ScaleProvider>
        <ToastProvider>
          <ThemeSettingsPanel />
        </ToastProvider>
      </ScaleProvider>
    </ThemeProvider>,
  );
}

beforeEach(() => {
  localStorage.clear();
  document.documentElement.removeAttribute("data-theme");
  document.documentElement.removeAttribute("style");
});
afterEach(() => localStorage.clear());

describe("deleting the custom theme in use", () => {
  it("goes back to the default theme", async () => {
    saveCustomTheme(MINE as never);
    localStorage.setItem("cuepoint-ui-lab-theme", "custom:mine");
    renderPanel();
    expect(document.documentElement.dataset.theme).toBe("custom:mine");

    await userEvent.click(screen.getByRole("button", { name: "More for Mine" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Delete…" }));
    await userEvent.click(
      within(screen.getByRole("dialog", { name: "Delete \u201cMine\u201d?" })).getByRole("button", { name: "Delete theme" }),
    );
    expect(screen.getByText("No custom themes yet.")).toBeInTheDocument();
    // The page is still drawn in the deleted theme, and the Theme select names a theme that is gone.
    expect(document.documentElement.dataset.theme).toBe("neoDark");
    expect(screen.getByRole("combobox", { name: "Theme" })).toHaveValue("neoDark");
  });
});
