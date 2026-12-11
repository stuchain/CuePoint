/** The step bar and the what's-left line (F2 B, S5 A). */
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";

import { ScaleProvider } from "../../../tokens/ScaleContext";
import { MatchSteps } from "./MatchStepBar";
import { WhatsLeft } from "./WhatsLeft";
import { matchSteps } from "./matchSteps";

function bar(overrides: Partial<React.ComponentProps<typeof MatchSteps>> = {}) {
  const props: React.ComponentProps<typeof MatchSteps> = {
    steps: matchSteps("playlists", false, false),
    onPick: vi.fn(),
    onCheck: vi.fn(),
    onSync: null,
    pastShown: false,
    onPast: vi.fn(),
    ...overrides,
  };
  render(
    <ScaleProvider>
      <MatchSteps {...props} />
    </ScaleProvider>,
  );
  return props;
}

describe("MatchSteps", () => {
  it("is a navigation named Match steps with an ordered list of four", () => {
    bar();
    const nav = screen.getByRole("navigation", { name: "Match steps" });
    expect(within(nav).getAllByRole("listitem")).toHaveLength(4);
    expect(nav.querySelector("ol")).not.toBeNull();
  });

  it("marks the current step with aria-current and nothing else", () => {
    bar({ steps: matchSteps("review", false, false) });
    const items = screen.getAllByRole("listitem");
    expect(items.map((item) => item.getAttribute("aria-current"))).toEqual([null, null, "step", null]);
  });

  it("draws a tick for done steps and the number for the others", () => {
    bar({ steps: matchSteps("review", false, false) });
    const markers = document.querySelectorAll(".match-steps__marker");
    expect(markers[0]!.querySelector("svg")).not.toBeNull();
    expect(markers[1]!.querySelector("svg")).not.toBeNull();
    expect(markers[2]!.textContent).toBe("3");
    expect(markers[3]!.textContent).toBe("4");
  });

  it("has no current step in Past matches, and shows its button pressed", () => {
    bar({ steps: matchSteps("past", false, false), pastShown: true });
    expect(document.querySelector('[aria-current="step"]')).toBeNull();
    expect(screen.getByRole("button", { name: "Past matches" })).toHaveAttribute("aria-pressed", "true");
  });

  it("makes Match plain text and the current step plain text", () => {
    bar({ steps: matchSteps("playlists", true, false) });
    expect(screen.queryByRole("button", { name: "Match" })).toBeNull();
    expect(screen.getByText("Match")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Pick playlists" })).toBeInTheDocument();
    const playlists = matchSteps("playlists", false, false);
    expect(playlists[0]!.state).toBe("current");
  });

  it("goes to the playlists and to the check", () => {
    const props = bar({ steps: matchSteps("past", false, false) });
    fireEvent.click(screen.getByRole("button", { name: "Pick playlists" }));
    fireEvent.click(screen.getByRole("button", { name: "Check" }));
    expect(props.onPick).toHaveBeenCalledTimes(1);
    expect(props.onCheck).toHaveBeenCalledTimes(1);
  });

  it("enables Sync and Reload Tag only when there is something to sync", () => {
    bar();
    expect(screen.getByRole("button", { name: "Sync and Reload Tag" })).toBeDisabled();
  });

  it("opens the Sync window from step 4 when it can", () => {
    const onSync = vi.fn();
    bar({ steps: matchSteps("review", false, false), onSync });
    fireEvent.click(screen.getByRole("button", { name: "Sync and Reload Tag" }));
    expect(onSync).toHaveBeenCalledTimes(1);
  });

  it("names what is checked in a dropdown and says what was chosen", () => {
    const onChoose = vi.fn();
    bar({
      steps: matchSteps("review", false, false),
      checking: {
        value: "all",
        options: [
          { value: "all", label: "All tracks" },
          { value: "7", label: "Peak time" },
        ],
        onChoose,
      },
    });
    const select = screen.getByRole("combobox", { name: "What is checked" });
    expect(select).toHaveValue("all");
    fireEvent.change(select, { target: { value: "7" } });
    expect(onChoose).toHaveBeenCalledWith("7");
  });

  it("has no dropdown outside a review", () => {
    bar();
    expect(screen.queryByRole("combobox")).toBeNull();
  });

  it("toggles Past matches", () => {
    const props = bar();
    fireEvent.click(screen.getByRole("button", { name: "Past matches" }));
    expect(props.onPast).toHaveBeenCalledTimes(1);
  });
});

describe("WhatsLeft", () => {
  const counts = { not_matched: 29, waiting: 23, unsaved: 236, no_match: 0 };

  it("shows the four counts, a button for each that is not zero", () => {
    render(<WhatsLeft counts={counts} onGo={vi.fn()} lastImport="3 days ago" />);
    expect(screen.getByText("What's left:")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "29 not looked up yet" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "23 to check" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "236 ready to sync" })).toBeInTheDocument();
    // A zero is plain text.
    expect(screen.queryByRole("button", { name: /no match/ })).toBeNull();
    expect(screen.getByText("0").closest(".match-left__item")).toHaveTextContent("0 no match");
    expect(screen.getByText("Last import 3 days ago")).toBeInTheDocument();
  });

  it("says which count was clicked", () => {
    const onGo = vi.fn();
    render(<WhatsLeft counts={{ ...counts, no_match: 12 }} onGo={onGo} />);
    fireEvent.click(screen.getByRole("button", { name: "29 not looked up yet" }));
    fireEvent.click(screen.getByRole("button", { name: "23 to check" }));
    fireEvent.click(screen.getByRole("button", { name: "236 ready to sync" }));
    fireEvent.click(screen.getByRole("button", { name: "12 no match" }));
    expect(onGo.mock.calls.map((call) => call[0])).toEqual(["not_matched", "waiting", "unsaved", "no_match"]);
    expect(screen.queryByText(/^Last import/)).toBeNull();
  });
});
