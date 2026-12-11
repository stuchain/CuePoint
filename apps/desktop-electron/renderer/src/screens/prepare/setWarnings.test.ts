/**
 * Every warning a Set's checks can give has words (PREP-05, DEC-106).
 *
 * `setWarnings.fixture.json` is produced by
 * `src/tests/unit/services/test_set_warnings_fixture.py` from the real engine,
 * one of each warning it can give. That test fails if the engine gains a
 * warning the file does not hold; this one fails if the file holds a warning
 * this module has no sentence for.
 */
import { describe, expect, it } from "vitest";

import fixture from "./setWarnings.fixture.json";
import {
  describeFileCheck,
  describeSetNotice,
  describeSetWarning,
  fitHint,
  fitOf,
  fitText,
  fitWords,
  isAcknowledgeable,
  type SetFileCheck,
  type SetNotice,
  type SetWarning,
} from "./setWarnings";

const WARNINGS = fixture.warnings as SetWarning[];
const NOTICES = fixture.notices as SetNotice[];
const FILES = fixture.files as SetFileCheck[];

describe("every warning the engine gives", () => {
  it("has seventeen, one per kind and detail", () => {
    const kinds = WARNINGS.map((w) => `${w.kind}:${w.detail}`);
    expect(new Set(kinds).size).toBe(17);
  });

  it.each(WARNINGS.map((w) => [`${w.kind}:${w.detail}`, w] as const))(
    "%s has a sentence of its own",
    (_, warning) => {
      const words = describeSetWarning(warning);
      expect(words).not.toMatch(/^Check: /);
      expect(words).not.toMatch(/undefined|NaN|null|\[object/);
    },
  );

  it("gives each warning a different sentence", () => {
    const sentences = WARNINGS.map(describeSetWarning);
    expect(new Set(sentences).size).toBe(sentences.length);
  });

  it("reads as a DJ would say it", () => {
    expect(WARNINGS.map(describeSetWarning)).toEqual([
      "Tempo jumps faster (+16.7%): 120 → 140",
      "Tempo jumps slower (−14.3%): 140 → 120",
      "Keys clash: 8A → 3B",
      "The track before has no BPM to compare",
      "This track has no BPM to compare",
      "Neither track has a BPM to compare",
      "The file was missing when files were last checked",
      "The file's drive was not connected when files were last checked",
      "The file could not be read when files were last checked",
      "Planned out at 5:30, after the track ends at 5:00",
      "Planned in at 5:10, after the track ends at 5:00",
      "1:00 over the 5:00 target",
      "1:00 over the 5:00 target, before 1 track still without times",
      "5:00 under the 10:00 target",
      "1 track slower than 118 BPM",
      "1 track faster than 122 BPM",
      "2 tracks outside 118–122 BPM",
    ]);
  });

  it("offers acknowledging only a transition's warnings", () => {
    const transitions = WARNINGS.filter(isAcknowledgeable).map((w) => w.kind);
    expect(new Set(transitions)).toEqual(
      new Set(["tempo_jump", "key_clash", "tempo_unknown"]),
    );
  });
});

describe("notices and file checks", () => {
  it("names a repeat's other places, counting from 1", () => {
    expect(NOTICES.map(describeSetNotice)).toEqual(["Also at 3"]);
    expect(describeSetNotice({ kind: "repeat", detail: "track", compared: { others: [0, 4, 8] } })).toBe(
      "Also at 1, 5 and 9",
    );
  });

  it("says a Set was never checked rather than that nothing is missing", () => {
    expect(FILES.map(describeFileCheck)).toEqual([
      "Files in this Set have never been checked, so a missing file would not show here",
      "1 track in this Set has never been checked",
      null,
    ]);
  });
});

describe("the words", () => {
  it("names the end of an open-ended range it crossed", () => {
    const base = { kind: "bpm_outside_range", acknowledged: false } as const;
    expect(
      describeSetWarning({
        ...base,
        detail: "below",
        compared: { min: 118, max: null, entries: [{ entry_id: 1, bpm: 110 }] },
      }),
    ).toBe("1 track slower than 118 BPM");
    expect(
      describeSetWarning({
        ...base,
        detail: "above",
        compared: { min: null, max: 122.5, entries: [{ entry_id: 1, bpm: 130 }, { entry_id: 2, bpm: 131 }] },
      }),
    ).toBe("2 tracks faster than 122.5 BPM");
  });

  it("counts untimed entries in the plural", () => {
    expect(
      describeSetWarning({
        kind: "over_target",
        detail: "partly_timed",
        compared: { target: 2400, planned: 2700, untimed: 3 },
        acknowledged: false,
      }),
    ).toBe("5:00 over the 40:00 target, before 3 tracks still without times");
  });

  it("names an unknown warning rather than saying nothing", () => {
    const future = { kind: "energy_drop", detail: "steep", compared: {}, acknowledged: false };
    expect(describeSetWarning(future as unknown as SetWarning)).toBe("Check: energy_drop");
  });
});

describe("fitOf: whether a track mixes in from the one before", () => {
  const warning = (kind: string, detail: string, acknowledged = false) =>
    WARNINGS.find((w) => w.kind === kind && w.detail === detail && w.acknowledged === acknowledged) ??
    ({ ...WARNINGS.find((w) => w.kind === kind && w.detail === detail)!, acknowledged } as SetWarning);
  const key = (acknowledged = false) => warning("key_clash", "no_relation", acknowledged);
  const jump = (acknowledged = false) => warning("tempo_jump", "faster", acknowledged);
  const unknown = (acknowledged = false) => warning("tempo_unknown", "to", acknowledged);

  it("fits when there is nothing to say", () => {
    expect(fitOf([])).toEqual({ keyOff: false, tempoOff: false, noKey: false, level: "fit", open: [] });
  });

  it("is one side off for a key clash alone", () => {
    const fit = fitOf([key()]);
    expect(fit).toMatchObject({ keyOff: true, tempoOff: false, level: "one" });
    expect(fit.open).toEqual([key()]);
  });

  it("is one side off for a tempo jump alone", () => {
    expect(fitOf([jump()])).toMatchObject({ keyOff: false, tempoOff: true, level: "one" });
  });

  it("is one side off for an unknown tempo alone", () => {
    expect(fitOf([unknown()])).toMatchObject({ keyOff: false, tempoOff: true, level: "one" });
  });

  it("is both off for a key clash with a tempo problem", () => {
    const fit = fitOf([jump(), key()]);
    expect(fit).toMatchObject({ keyOff: true, tempoOff: true, level: "both" });
    expect(fit.open).toHaveLength(2);
  });

  it("is still one side off when two warnings are both about tempo", () => {
    expect(fitOf([jump(), unknown()]).level).toBe("one");
  });

  it("counts an accepted warning as fit", () => {
    expect(fitOf([key(true), jump(true)])).toEqual({
      keyOff: false,
      tempoOff: false,
      noKey: false,
      level: "fit",
      open: [],
    });
  });

  it("leaves an accepted warning out of the open ones", () => {
    const fit = fitOf([jump(), key(true)]);
    expect(fit).toMatchObject({ keyOff: false, tempoOff: true, level: "one" });
    expect(fit.open).toEqual([jump()]);
  });

  it("ignores warnings that are not about the change into the track", () => {
    const others = WARNINGS.filter(
      (w) => !["key_clash", "tempo_jump", "tempo_unknown"].includes(w.kind),
    ).map((w) => ({ ...w, acknowledged: false }) as SetWarning);
    expect(others.length).toBeGreaterThan(0);
    expect(fitOf(others)).toEqual({ keyOff: false, tempoOff: false, noKey: false, level: "fit", open: [] });
  });

  it("says No key when a key is missing on either side, and nothing else is wrong", () => {
    const fit = fitOf([], false);
    expect(fit).toMatchObject({ keyOff: false, tempoOff: false, noKey: true, level: "fit", open: [] });
    expect(fitWords(fit)).toEqual([{ word: "No key", tone: "none" }]);
  });

  it("keeps the tempo chip beside No key", () => {
    const fit = fitOf([jump()], false);
    expect(fit).toMatchObject({ keyOff: false, tempoOff: true, noKey: true });
    expect(fitWords(fit).map((chip) => chip.word)).toEqual(["Tempo", "No key"]);
  });

  it("does not claim No key when a key clash is on record", () => {
    expect(fitOf([key()], false).noKey).toBe(false);
  });
});

describe("fitWords: the Fit cell in words", () => {
  const warning = (kind: string, detail: string) =>
    ({ ...WARNINGS.find((w) => w.kind === kind && w.detail === detail)!, acknowledged: false }) as SetWarning;
  const key = () => warning("key_clash", "no_relation");
  const jump = () => warning("tempo_jump", "faster");
  const words = (transition: SetWarning[], keysKnown = true) =>
    fitWords(fitOf(transition, keysKnown)).map((chip) => `${chip.word}:${chip.tone}`);

  it("is OK in green when it mixes in", () => {
    expect(words([])).toEqual(["OK:success"]);
  });

  it("is Key in amber for a key clash alone", () => {
    expect(words([key()])).toEqual(["Key:warning"]);
  });

  it("is Tempo in amber for a tempo jump alone", () => {
    expect(words([jump()])).toEqual(["Tempo:warning"]);
  });

  it("is Key and Tempo when both are off", () => {
    expect(words([jump(), key()])).toEqual(["Key:warning", "Tempo:warning"]);
  });

  it("is a dashed No key when the keys cannot be told", () => {
    expect(words([], false)).toEqual(["No key:none"]);
  });

  it("gives the words for sorting and the label", () => {
    expect(fitText(fitOf([]))).toBe("OK");
    expect(fitText(fitOf([jump(), key()]))).toBe("Key, Tempo");
    expect(fitText(fitOf([jump()], false))).toBe("Tempo, No key");
    expect(fitText(fitOf([], false))).toBe("No key");
  });

  it("keeps the full warning text for the hint, and says why for No key", () => {
    expect(fitHint(fitOf([]))).toBe("Mixes in fine");
    expect(fitHint(fitOf([jump(), key()]))).toMatch(/^Tempo jumps.*\. Keys clash/);
    expect(fitHint(fitOf([], false))).toBe("One of the two tracks has no key, so the key cannot be compared");
    expect(fitHint(fitOf([jump()], false))).toMatch(/^Tempo jumps.*\. One of the two tracks has no key/);
  });
});
