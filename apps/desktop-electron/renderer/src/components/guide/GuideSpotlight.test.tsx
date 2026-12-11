import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation, useNavigate } from "react-router-dom";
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

  it("outlines the strip's Sign in to Beatport button while signed out", async () => {
    renderSpotlight(
      <span className="cp-status__tail">
        <span className="cp-status__beatport">Beatport · not signed in</span>
        <button type="button" className="cp-status__sign-in">
          Sign in to Beatport
        </button>
      </span>,
    );

    act(() => showMe("sign-in"));

    await screen.findByRole("group", { name: "Show me" });
    expect(screen.getByRole("button", { name: "Sign in to Beatport" })).toHaveFocus();
  });

  it("opens the page first", async () => {
    renderSpotlight(null, "/library");
    act(() => showMe("sync"));
    expect(screen.getByTestId("where")).toHaveTextContent("/clean");
    expect(await screen.findByText("Open a playlist's review in Clean first", {}, { timeout: 3000 })).toBeInTheDocument();
  });

  it("says where to go when the control is not on screen, instead of failing", async () => {
    renderSpotlight(null, "/clean");
    act(() => showMe("check"));
    expect(await screen.findByText("Open a playlist's review in Clean first")).toBeInTheDocument();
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
    expect(await screen.findByText("Open Clean's Playlists first")).toBeInTheDocument();
  });
});

describe("Show me, past the first look", () => {
  it("opens the page with the state it was given, even when it is already on that page", async () => {
    function Page() {
      const state = useLocation().state as { cuepointCleanReview?: unknown } | null;
      return <span data-testid="state">{JSON.stringify(state?.cuepointCleanReview ?? null)}</span>;
    }
    renderSpotlight(<Page />, "/clean");
    act(() => showMe("check", { cuepointCleanReview: { playlistId: 3, name: "Sunset" } }));
    await waitFor(() => expect(screen.getByTestId("state")).toHaveTextContent('{"playlistId":3,"name":"Sunset"}'));
  });

  it("ends when the person goes to another page", async () => {
    let go: (to: string) => void = () => {};
    function Goer() {
      go = useNavigate();
      return null;
    }
    renderSpotlight(
      <>
        <Goer />
        <button type="button">Next to check</button>
      </>,
      "/clean",
    );
    act(() => showMe("check"));
    await screen.findByRole("group", { name: "Show me" });
    act(() => go("/keys"));
    await waitFor(() => expect(screen.queryByRole("group", { name: "Show me" })).toBeNull());
  });

  it("ends when the control it points at is pressed", async () => {
    renderSpotlight(<button type="button">Sync to files…</button>, "/clean");
    act(() => showMe("sync"));
    await screen.findByRole("group", { name: "Show me" });
    await userEvent.click(screen.getByRole("button", { name: "Sync to files…" }));
    expect(screen.queryByRole("group", { name: "Show me" })).toBeNull();
  });

  it("makes the status strip's words reachable by keyboard while the tip is up, and puts them back", async () => {
    renderSpotlight(<span className="cp-status__beatport">Beatport · not signed in</span>, "/library");
    const words = screen.getByText("Beatport · not signed in");
    expect(words).not.toHaveAttribute("tabindex");
    act(() => showMe("sign-in"));
    await screen.findByRole("group", { name: "Show me" });
    expect(words).toHaveFocus();
    act(() => endShowMe());
    expect(words).not.toHaveAttribute("tabindex");
  });
});
