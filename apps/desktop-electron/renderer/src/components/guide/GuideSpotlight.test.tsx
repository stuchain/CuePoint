import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it } from "vitest";

import { GuideSpotlight } from "./GuideSpotlight";
import { endShowMe, showMe } from "./spotlightTargets";

function Where() {
  return <span data-testid="where">{useLocation().pathname}</span>;
}

function renderSpotlight(page: React.ReactNode = null, at = "/library") {
  return render(
    <MemoryRouter initialEntries={[at]}>
      <Where />
      {page}
      <GuideSpotlight />
    </MemoryRouter>,
  );
}

afterEach(() => {
  act(() => endShowMe());
});

describe("Show me", () => {
  it("outlines the real control, focuses it, and says what it is", async () => {
    renderSpotlight(<button type="button">Match ticked playlists</button>, "/clean");

    act(() => showMe("match"));

    const tip = await screen.findByRole("group", { name: "Show me" });
    expect(tip).toHaveTextContent("Press Match");
    expect(tip).toHaveTextContent("Step 3 of 6");
    expect(screen.getByRole("button", { name: "Match ticked playlists" })).toHaveFocus();
    expect(document.querySelector(".cp-spotlight__outline")).not.toBeNull();
  });

  it("opens the page first", async () => {
    renderSpotlight(null, "/library");
    act(() => showMe("sync"));
    expect(screen.getByTestId("where")).toHaveTextContent("/clean");
    expect(await screen.findByText("Open Clean first", {}, { timeout: 3000 })).toBeInTheDocument();
  });

  it("says where to go when the control is not on screen, instead of failing", async () => {
    renderSpotlight(null, "/clean");
    act(() => showMe("check"));
    expect(await screen.findByText("Open Clean first")).toBeInTheDocument();
    expect(document.querySelector(".cp-spotlight__outline")).toBeNull();
  });

  it("closes with Got it", async () => {
    renderSpotlight(<button type="button">Sync to files…</button>, "/clean");
    act(() => showMe("sync"));
    await userEvent.click(await screen.findByRole("button", { name: "Got it" }));
    expect(screen.queryByRole("group", { name: "Show me" })).toBeNull();
  });

  it("closes with Escape, and does not trap focus", async () => {
    renderSpotlight(<button type="button">Next to check</button>, "/clean");
    act(() => showMe("check"));
    await screen.findByRole("group", { name: "Show me" });

    await userEvent.keyboard("{Escape}");

    expect(screen.queryByRole("group", { name: "Show me" })).toBeNull();
    // The control stays where focus was put: nothing was moved away from it.
    expect(screen.getByRole("button", { name: "Next to check" })).toHaveFocus();
  });

  it("passes over a control in a page kept hidden", async () => {
    renderSpotlight(
      <div style={{ display: "none" }}>
        <button type="button">Match ticked playlists</button>
      </div>,
      "/clean",
    );
    act(() => showMe("match"));
    expect(await screen.findByText("Open Clean first")).toBeInTheDocument();
  });
});
