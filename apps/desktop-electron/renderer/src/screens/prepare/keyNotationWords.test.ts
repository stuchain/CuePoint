/** F2: places outside KeyChip write a key as "Keys written as" says, not always as a Camelot code. */
import { afterEach, describe, expect, it } from "vitest";

import { keyLabel } from "../../components/wheel/camelot";
import { resetKeyNotationForTests, saveKeyNotation, loadKeyNotation } from "../../components/wheel/keyNotationSetting";
import { trackFactParts } from "../../format/trackFacts";
import { describeSetWarning, spokenSetWarning } from "./setWarnings";

afterEach(() => {
  saveKeyNotation("camelot");
  resetKeyNotationForTests();
});

describe("Keys written as Musical", () => {
  it("chips say Am for 8A", () => {
    saveKeyNotation("musical");
    expect(keyLabel("8A", loadKeyNotation())).toBe("Am");
  });

  it("the Set's key clash warning (Fit cell hint, transition strip, Inspector) says Am → D♭", () => {
    saveKeyNotation("musical");
    const text = describeSetWarning({
      kind: "key_clash",
      detail: "no_relation",
      compared: { from: "8A", to: "3B" },
      acknowledged: false,
    } as never);
    expect(text).toBe("Keys clash: Am → D♭");
  });

  it("Clean's candidate facts line follows the chosen key names", () => {
    saveKeyNotation("musical");
    expect(trackFactParts({ label: "L", key: "8A", bpm: 124 })).toContain("Am");
  });

  it("a screen reader hears the long key names", () => {
    saveKeyNotation("musical");
    const warning = { kind: "key_clash", detail: "no_relation", compared: { from: "8A", to: "3B" }, acknowledged: false };
    expect(spokenSetWarning(warning as never)).toBe("Keys clash: A minor → D♭ major");
  });
});
