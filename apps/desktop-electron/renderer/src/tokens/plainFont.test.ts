/**
 * The Plain font setting (R1): off until chosen, stored under one key, written on the page as
 * `data-font="plain"` (where tokens.css turns it into Inter on controls), applied at start.
 */
import { afterEach, describe, expect, it } from "vitest";

import {
  PLAIN_FONT_STORAGE_KEY,
  applyPlainFont,
  loadPlainFont,
  resetPlainFontForTests,
  savePlainFont,
} from "./plainFont";

const html = document.documentElement;

afterEach(() => {
  localStorage.clear();
  delete html.dataset.font;
  resetPlainFontForTests();
});

describe("the Plain font setting", () => {
  it("is off by default, and writes no attribute", () => {
    expect(PLAIN_FONT_STORAGE_KEY).toBe("cuepoint-plain-font");
    expect(loadPlainFont()).toBe(false);
    applyPlainFont();
    expect(html.dataset.font).toBeUndefined();
  });

  it("is applied at start from what is stored", () => {
    localStorage.setItem(PLAIN_FONT_STORAGE_KEY, "true");
    applyPlainFont();
    expect(html.dataset.font).toBe("plain");
  });

  it("stores the choice and writes data-font on the page, and off removes both", () => {
    savePlainFont(true);
    expect(localStorage.getItem(PLAIN_FONT_STORAGE_KEY)).toBe("true");
    expect(html.dataset.font).toBe("plain");
    savePlainFont(false);
    expect(localStorage.getItem(PLAIN_FONT_STORAGE_KEY)).toBeNull();
    expect(html.dataset.font).toBeUndefined();
  });

  it("reads anything but true as off", () => {
    localStorage.setItem(PLAIN_FONT_STORAGE_KEY, "yes");
    expect(loadPlainFont()).toBe(false);
  });

  it("still applies for the session when storage refuses to write or read", () => {
    const set = Storage.prototype.setItem;
    const get = Storage.prototype.getItem;
    Storage.prototype.setItem = () => {
      throw new Error("storage disabled");
    };
    try {
      savePlainFont(true);
      expect(html.dataset.font).toBe("plain");
    } finally {
      Storage.prototype.setItem = set;
    }
    Storage.prototype.getItem = () => {
      throw new Error("storage disabled");
    };
    try {
      expect(loadPlainFont()).toBe(false);
    } finally {
      Storage.prototype.getItem = get;
    }
  });
});
