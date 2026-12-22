// Regression G1: Show me for step 3 (Match) while Beatport is signed out.
// The guide lets the person skip step 2 (sign-in), so step 3 becomes the step to do. Clean's
// Playlists then shows "Sign in to match" in place of "Match ticked playlists" (PlaylistsView.tsx),
// and Show me finds nothing, telling the person to "Open Clean's Playlists first" while they are on it.
import { act, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it } from "vitest";

import { MATCH_TICKED_LABEL, SIGN_IN_TO_MATCH_LABEL } from "../../screens/clean/match/matchPlaylists";
import { GuideSpotlight } from "./GuideSpotlight";
import { endShowMe, SHOW_ME, showMe } from "./spotlightTargets";

afterEach(() => {
  act(() => endShowMe());
});

describe("Show me on Match while signed out (G1)", () => {
  it("points at Clean's main button instead of saying to open the page the person is on", async () => {
    render(
      <MemoryRouter initialEntries={["/clean"]}>
        {/* What PlaylistsView draws in the Match button's place while signed out. */}
        <button type="button">{SIGN_IN_TO_MATCH_LABEL}</button>
        <GuideSpotlight />
      </MemoryRouter>,
    );

    act(() => showMe("match"));

    const tip = await screen.findByRole("group", { name: "Show me" }, { timeout: 3000 });
    expect(tip).not.toHaveTextContent("Open Clean's Playlists first");
    expect(document.querySelector(".cp-spotlight__outline")).not.toBeNull();
  });
});

describe("Show me on Match with the guide's own button on screen (G1 review)", () => {
  it("points at Clean's button, not the guide panel's", async () => {
    render(
      <MemoryRouter initialEntries={["/clean"]}>
        <aside className="cp-guide">
          <button type="button">{SIGN_IN_TO_MATCH_LABEL}</button>
        </aside>
        <button type="button" data-testid="clean">
          {SIGN_IN_TO_MATCH_LABEL}
        </button>
        <GuideSpotlight />
      </MemoryRouter>,
    );
    expect(SHOW_ME.match?.find()).toBe(screen.getByTestId("clean"));
  });

  it("names the button to press as it reads", () => {
    const button = document.createElement("button");
    button.textContent = SIGN_IN_TO_MATCH_LABEL;
    expect(SHOW_ME.match?.tipFor?.(button)?.text).toContain(`press ${MATCH_TICKED_LABEL}.`);
  });
});
