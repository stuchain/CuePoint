/**
 * The counts as a list (PAGES-16): the accessible reading of the wheel's numbers.
 *
 * Every key the sources hold, in Camelot order, each as the Library's key chip with its name, a
 * bar in the chart's one violet ink (the chip carries the key's colour, D22) and its count written
 * out, then "— No key" as one more row (C258).
 * A row is a button that chooses its key (Ctrl or Command adds one, Shift takes a run); the keys
 * that mix with the one asked about say so in words, so the light is never color alone.
 */
import { useMemo, useRef, type CSSProperties, type KeyboardEvent } from "react";

import type { KeyPopulationEntry } from "../../api/cuepointBridge.types";
import { countedName, keyName } from "../../components/wheel/camelot";
import type { PickModifiers } from "../../components/wheel/CamelotWheel";
import { RankBar } from "../../components/charts/RankBar";
import { Hint } from "../../components/Hint";
import { KeyChip } from "../../components/wheel";
import { formatCount } from "../../format/counts";
import { NO_VALUE } from "../../format/words";
import { changedMark, useCountChanges } from "../../components/wheel/useCountChanges";
import { fileCountWords, keysListRows, type KeysListRow } from "./keysCounts";

interface KeysCountsListProps {
  keys: readonly KeyPopulationEntry[];
  noKey: number;
  chosen: ReadonlySet<string>;
  noneChosen: boolean;
  /** The keys the engine says mix with `mixKey`, and what each is to it. */
  lit: ReadonlyMap<string, "same" | "adjacent" | "relative">;
  mixKey: string | null;
  onPick: (code: string, modifiers: PickModifiers) => void;
  onPickNone: () => void;
}

/** What the no-key row is called to a screen reader: the words the page has always used. */
const NO_KEY_NAME = "No key";
const NO_KEY_HINT = "Every track here has a key";

/** How long letters typed in the list build one word for type-ahead (M481), in ms. */
const TYPE_AHEAD_MS = 700;

export function KeysCountsList({
  keys,
  noKey,
  chosen,
  noneChosen,
  lit,
  mixKey,
  onPick,
  onPickNone,
}: KeysCountsListProps) {
  const counts = useMemo(() => new Map(keys.map((entry) => [entry.code, entry.count])), [keys]);
  const marks = useCountChanges(counts);
  const rows = useMemo(() => keysListRows(keys, noKey), [keys, noKey]);

  // Type-ahead (M481): "8" then "a" within a moment goes to 8A; a name's first letters work too ("a" then
  // the cycle of keys starting with A). The row takes focus; Enter or Space chooses it as a click does.
  const typed = useRef({ text: "", timer: 0 });
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key.length !== 1 || event.ctrlKey || event.metaKey || event.altKey) return;
    if (event.key === " " && typed.current.text === "") return;
    event.preventDefault();
    window.clearTimeout(typed.current.timer);
    typed.current.text += event.key.toLowerCase();
    typed.current.timer = window.setTimeout(() => {
      typed.current.text = "";
    }, TYPE_AHEAD_MS);
    const word = typed.current.text;
    const buttons = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>("button[data-code]"));
    const from = buttons.findIndex((button) => button === document.activeElement);
    // One repeated letter cycles through the rows that start with it.
    const wanted = /^(.)\1+$/.test(word) ? word[0]! : word;
    const start = wanted.length === 1 ? from + 1 : Math.max(from, 0);
    for (let step = 0; step < buttons.length; step += 1) {
      const button = buttons[(start + step) % buttons.length]!;
      const code = button.dataset.code!;
      const names = [code, keyName(code)].map((name) => name.toLowerCase());
      if (names.some((name) => name.startsWith(wanted))) {
        button.focus();
        return;
      }
    }
  };
  return (
    <div className="keys-counts" role="group" aria-label="Keys in these sources" onKeyDown={onKeyDown}>
      <ul className="keys-counts__list">
        {rows.map((row) =>
          row.kind === "none" ? (
            <li key="none" data-line="no-key">
              <KeysNoKeyButton row={row} noneChosen={noneChosen} onPickNone={onPickNone} />
            </li>
          ) : (
            <li key={row.code} data-line="key">
              <KeyRow
                row={row}
                chosen={chosen.has(row.code!)}
                relation={lit.get(row.code!)}
                mixKey={mixKey}
                changed={changedMark(marks, row.code!)}
                onPick={onPick}
              />
            </li>
          ),
        )}
      </ul>
    </div>
  );
}

function KeyRow({
  row,
  chosen,
  relation,
  mixKey,
  changed,
  onPick,
}: {
  row: KeysListRow;
  chosen: boolean;
  relation: "same" | "adjacent" | "relative" | undefined;
  mixKey: string | null;
  changed: ReturnType<typeof changedMark>;
  onPick: KeysCountsListProps["onPick"];
}) {
  const code = row.code!;
  return (
    <button
      type="button"
      className="keys-counts__row"
      style={{ "--key": `var(--key-${code})` } as CSSProperties}
      data-code={code}
      aria-pressed={chosen}
      aria-label={
        row.file > 0
          ? `${countedName(code, row.count, chosen, relation)}, ${fileCountWords(row.file)}`
          : countedName(code, row.count, chosen, relation)
      }
      data-lit={relation}
      onClick={(event) =>
        onPick(code, {
          ctrlKey: event.ctrlKey,
          metaKey: event.metaKey,
          shiftKey: event.shiftKey,
        })
      }
    >
      <span className="keys-counts__code">
        <KeyChip value={code} />
      </span>
      <span className="keys-counts__name">{keyName(code)}</span>
      {relation && relation !== "same" && mixKey && (
        <span className="keys-counts__mix">mixes with {mixKey}</span>
      )}
      <span
        className="keys-counts__bar"
        aria-hidden="true"
        data-bar
        data-changed={changed}
        data-percent={row.percent}
      >
        <RankBar share={row.percent / 100} />
      </span>
      <span className="keys-counts__count" data-changed={changed}>
        {formatCount(row.count)}
        {row.file > 0 && (
          // DEC-324: how many of these only have the file's key, not checked on Beatport yet.
          <span className="keys-counts__file" aria-hidden="true">
            {` \u00b7 ${formatCount(row.file)}?`}
          </span>
        )}
      </span>
    </button>
  );
}

/**
 * "— No key  47": the tracks without a Beatport key, a button that chooses them. The list ends
 * with it, and the wheel view draws it under the wheel, so it is on the page in both.
 */
function KeysNoKeyButton({
  row,
  noneChosen,
  onPickNone,
  bar = true,
}: {
  row: KeysListRow;
  noneChosen: boolean;
  onPickNone: () => void;
  /** The wheel view draws the row without a bar: there is nothing to compare it with. */
  bar?: boolean;
}) {
  return (
    <Hint text={row.count === 0 ? NO_KEY_HINT : undefined}>
      <button
        type="button"
        className="keys-counts__row keys-counts__row--none"
        style={{ "--key": "var(--fg-muted)" } as CSSProperties}
        aria-pressed={noneChosen}
        aria-label={`${NO_KEY_NAME}: ${formatCount(row.count)}`}
        aria-disabled={row.count === 0 ? true : undefined}
        onClick={() => {
          if (row.count > 0) onPickNone();
        }}
      >
        {/* The spaces between the grid's cells draw nothing; they keep the words apart for an
            accessibility check, which otherwise reads the row as "—No key0", not its name. */}
        <span className="keys-counts__code">{NO_VALUE}</span>{" "}
        <span className="keys-counts__name">No key</span>{" "}
        {bar ? (
          <span className="keys-counts__bar" aria-hidden="true" data-bar data-percent={row.percent}>
            <RankBar share={row.percent / 100} />
          </span>
        ) : (
          <span aria-hidden="true" />
        )}{" "}
        <span className="keys-counts__count">{formatCount(row.count)}</span>
      </button>
    </Hint>
  );
}

/** The no-key row on its own, for the wheel view: the same row, the same place in the list's grid. */
export function KeysNoKeyRow({
  noKey,
  noneChosen,
  onPickNone,
}: Pick<KeysCountsListProps, "noKey" | "noneChosen" | "onPickNone">) {
  const row = useMemo(() => keysListRows([], noKey).at(-1)!, [noKey]);
  return (
    <ul className="keys-counts__list" data-line="no-key">
      <li>
        <KeysNoKeyButton row={row} noneChosen={noneChosen} onPickNone={onPickNone} bar={false} />
      </li>
    </ul>
  );
}
