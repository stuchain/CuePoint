/**
 * Rate and Favorite in the Library's selection bar (E4, K4): "Rate" opens one to five stars and
 * Clear rating, a heart toggles Favorite for all the selected tracks, both before Play. They are the
 * first to fold into More when the bar is narrow.
 */
import { describe, expect, it, vi } from "vitest";
import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ACTION_GROUPS, barFoldOrder, type TrackActionGroup } from "./trackActions";
import { LibrarySelectionBar } from "./LibrarySelectionBar";
import { expectNoAxeViolations } from "../../test/axe";

const groups: TrackActionGroup[] = ACTION_GROUPS.map(({ id, label }) => ({
  id,
  label,
  items: [{ id: `${id}-entry`, label: `${label} entry`, onSelect: vi.fn() }],
  disabledReason: null,
}));

function renderBar(favorite: boolean | null = false, extra: Partial<React.ComponentProps<typeof LibrarySelectionBar>> = {}) {
  const onRate = vi.fn();
  const onFavorite = vi.fn();
  const onOpenGroup = vi.fn();
  const view = render(
    <LibrarySelectionBar
      groups={groups}
      selected={3}
      describedByQuery={false}
      openGroup={null}
      onOpenGroup={onOpenGroup}
      onClear={vi.fn()}
      quick={{ rating: null, favorite, onRate, onFavorite }}
      {...extra}
    />,
  );
  return { onRate, onFavorite, onOpenGroup, ...view };
}

describe("Rate and Favorite in the selection bar", () => {
  it("draws Rate and a heart before Play", () => {
    renderBar();
    const names = within(screen.getByRole("toolbar", { name: "Selection" }))
      .getAllByRole("button")
      .map((button) => button.getAttribute("aria-label") ?? button.textContent);
    const from = names.indexOf("Rate");
    expect(from).toBeGreaterThan(-1);
    expect(names.slice(from, from + 4)).toEqual(["Rate", "Favorite", "Play", "Organize"]);
  });

  it("is drawn only when the page offers it", () => {
    renderBar(false, { quick: undefined });
    expect(screen.queryByRole("button", { name: "Rate" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Favorite" })).toBeNull();
  });

  it("opens one to five stars and Clear rating, and rates with the one chosen", async () => {
    const { onRate } = renderBar();
    const rate = screen.getByRole("button", { name: "Rate" });
    expect(rate).toHaveAttribute("aria-haspopup", "menu");
    await userEvent.click(rate);
    const menu = screen.getByRole("menu");
    const labels = within(menu).getAllByRole("menuitem").map((item) => item.textContent);
    expect(labels).toEqual(["1 star", "2 stars", "3 stars", "4 stars", "5 stars", "Clear rating"]);
    await userEvent.click(within(menu).getByRole("menuitem", { name: "3 stars" }));
    expect(onRate).toHaveBeenCalledWith(3);
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("marks the rating the selected tracks share", async () => {
    renderBar(false, { quick: { rating: 4, favorite: false, onRate: vi.fn(), onFavorite: vi.fn() } });
    await userEvent.click(screen.getByRole("button", { name: "Rate" }));
    const menu = screen.getByRole("menu");
    expect(within(menu).getByRole("menuitemcheckbox", { name: "4 stars" })).toHaveAttribute("aria-checked", "true");
    expect(within(menu).getByRole("menuitemcheckbox", { name: "2 stars" })).toHaveAttribute("aria-checked", "false");
  });

  it("clears the rating from the menu", async () => {
    const { onRate } = renderBar();
    await userEvent.click(screen.getByRole("button", { name: "Rate" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Clear rating" }));
    expect(onRate).toHaveBeenCalledWith(null);
  });

  it("favorites all of them when they are not all favorites", async () => {
    const { onFavorite } = renderBar(null);
    await userEvent.click(screen.getByRole("button", { name: "Favorite" }));
    expect(onFavorite).toHaveBeenCalledWith(true);
  });

  it("removes the favorite when all of them are favorites, and says so", async () => {
    const { onFavorite } = renderBar(true);
    expect(screen.queryByRole("button", { name: "Favorite" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Remove from favorites" }));
    expect(onFavorite).toHaveBeenCalledWith(false);
  });

  it("is on the bar's one Tab stop: the arrows move onto Rate and the heart", async () => {
    renderBar();
    const first = screen.getByRole("button", { name: "Rate" });
    expect(first).toHaveAttribute("tabindex", "0");
    expect(screen.getByRole("button", { name: "Favorite" })).toHaveAttribute("tabindex", "-1");
    act(() => first.focus());
    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByRole("button", { name: "Favorite" })).toHaveFocus();
    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByRole("button", { name: "Play" })).toHaveFocus();
  });

  it("opens Rate on the Down arrow", async () => {
    renderBar();
    act(() => screen.getByRole("button", { name: "Rate" }).focus());
    await userEvent.keyboard("{ArrowDown}");
    expect(screen.getByRole("menu")).toBeInTheDocument();
  });

  it("has no accessibility violations", async () => {
    renderBar();
    await expectNoAxeViolations();
  });
});

describe("what folds into More first", () => {
  it("folds the heart, then Rate, then the groups from the end", () => {
    expect(barFoldOrder(["rate", "favorite"], ["play", "organize", "beatport"])).toEqual([
      "favorite",
      "rate",
      "beatport",
      "organize",
      "play",
    ]);
  });

  it("is the groups alone without the quick buttons", () => {
    expect(barFoldOrder([], ["play", "organize"])).toEqual(["organize", "play"]);
  });
});
