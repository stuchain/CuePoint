import { MissingValue } from "../MissingValue";
import { keyLabel, keyName } from "./camelot";
import { useKeyNotation } from "./keyNotationSetting";
import { KeyMark } from "./keySource";
import { KEY_SOURCE_WORDS, type KeySource } from "./keySourceWords";
import { WheelButton } from "./WheelButton";
import { camelotOf } from "./keyColour";
import "./KeyChip.css";

/**
 * A key as a Camelot-coloured chip (R4-2), and the one place a chip is written. The words follow
 * Settings › Tables › Keys written as (K1 to K3: "8A", "Am" or "8A · Am"; display only, so files and
 * exports keep their own notation). The chip reads that one store through `useSyncExternalStore`,
 * which is cheap, and the tables that draw a chip per row are virtualised. The hint (`data-hint`,
 * drawn by the one delegated OverflowHintHost, not a native title) is the key's name (pass `wheel`
 * to make it the button that opens the wheel), and the colours come from the class alone (no
 * style), so the colour is always the Camelot code's. Text that is not a key is shown as it came,
 * and no key is a dash (DEC-201).
 *
 * `source` says whose key it is (E1/K1, DEC-324), for a chip that draws a track's key: a small
 * "✓" after the code for a key checked on Beatport or set by you, a muted "?" for the file's own
 * key that Beatport has not checked yet. The marks are `aria-hidden`; the words are the hint and
 * a visually hidden text after the code. A chip with no `source` (the filters, statistics and Discover, which show a
 * code and nothing about a track) stays unmarked.
 */
export function KeyChip({
  value,
  wheel,
  source,
  hint,
}: {
  value: string | null | undefined;
  /** Make the chip the button that opens the Camelot wheel (Track details, the player bar): which surface it opens for. */
  wheel?: "details" | "player";
  /** Whose key this is: Beatport's or yours draw "✓", the file's "?". Absent or null draws no mark. */
  source?: KeySource | null;
  /** Words for the chip's hint in place of the key's name, where the place has something to say about the key. */
  hint?: string;
}) {
  const notation = useKeyNotation();
  const text = (value ?? "").trim();
  if (wheel) return <WheelButton source={wheel} keyName={text} />;
  if (text === "") return <MissingValue />;
  const code = camelotOf(text);
  if (!code) return <span>{text}</span>;
  const words = source ? KEY_SOURCE_WORDS[source] : null;
  const label = keyLabel(code, notation);
  return (
    <span
      className={`key-chip key-chip--${code}${words ? " key-chip--marked" : ""} cp-data`}
      data-hint={hint ?? (words ? `${keyName(code)} · ${words}` : keyName(code))}
    >
      {label}
      {source && <KeyMark source={source} />}
      {/* A plain span is not named by aria-label, so the words are text a screen reader reads. */}
      {words && <span className="cp-visually-hidden">{`, ${words}`}</span>}
    </span>
  );
}
