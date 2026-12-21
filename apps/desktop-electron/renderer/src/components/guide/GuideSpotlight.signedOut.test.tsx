// Regression G1: Show me for step 3 (Match) while Beatport is signed out.
// The guide lets the person skip step 2 (sign-in), so step 3 becomes the step to do. Clean's
// Playlists then shows "Sign in to match" in place of "Match ticked playlists" (PlaylistsView.tsx),
// and Show me finds nothing, telling the person to "Open Clean's Playlists first" while they are on it.
import { act, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it } from "vitest";

import { SIGN_IN_TO_MATCH_LABEL } from "../../screens/clean/match/matchPlaylists";
import { GuideSpotlight } from "./GuideSpotlight";
import { endShowMe, showMe } from "./spotlightTargets";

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
