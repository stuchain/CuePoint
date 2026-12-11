import { describe, expect, it, vi } from "vitest";

import { favoriteBarItem, rateBarItems } from "./trackActions";

describe("the bar's Rate and Favorite entries", () => {
  it("lists one to five stars, then Clear rating, rating with what was chosen", () => {
    const onRate = vi.fn();
    const items = rateBarItems(onRate);
    expect(items.map((item) => item.label)).toEqual(["1 star", "2 stars", "3 stars", "4 stars", "5 stars", "Clear rating"]);
    items[2]!.onSelect();
    expect(onRate).toHaveBeenLastCalledWith(3);
    items[5]!.onSelect();
    expect(onRate).toHaveBeenLastCalledWith(null);
  });

  it("names what Favorite will do", () => {
    const onFavorite = vi.fn();
    const add = favoriteBarItem(false, onFavorite);
    expect(add.label).toBe("Add to favorites");
    add.onSelect();
    expect(onFavorite).toHaveBeenLastCalledWith(true);
    expect(favoriteBarItem(null, onFavorite).label).toBe("Add to favorites");
    const remove = favoriteBarItem(true, onFavorite);
    expect(remove.label).toBe("Remove from favorites");
    remove.onSelect();
    expect(onFavorite).toHaveBeenLastCalledWith(false);
  });
});
