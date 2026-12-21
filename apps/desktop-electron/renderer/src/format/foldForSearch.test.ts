import { describe, expect, it } from "vitest";

import { foldForSearch } from "./foldForSearch";

describe("foldForSearch (A5)", () => {
  it("ignores case and accents on both sides", () => {
    expect(foldForSearch("Café del Mar")).toContain(foldForSearch("CAFE"));
    expect(foldForSearch("Âme")).toContain(foldForSearch("ame"));
  });
  it("meets a composed and a decomposed accent", () => {
    expect(foldForSearch("Beyonce\u0301")).toBe(foldForSearch("Beyonc\u00e9"));
  });
  it("folds the letters that are not an accent on another, as the engine does", () => {
    expect(foldForSearch("Røyksopp")).toBe("royksopp");
    expect(foldForSearch("Straße")).toBe("strasse");
    expect(foldForSearch("Æon")).toBe("aeon");
  });
  it("leaves scripts without accents whole and handles empty input", () => {
    expect(foldForSearch("テクノ")).toBe("テクノ");
    expect(foldForSearch(null)).toBe("");
  });
});
