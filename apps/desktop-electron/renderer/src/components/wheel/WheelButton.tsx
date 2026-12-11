import { Hint } from "../Hint";
import { keyLabel } from "./camelot";
import { camelotOf } from "./keyColour";
import { KeyMark } from "./keySource";
import { KEY_SOURCE_WORDS, type KeySource } from "./keySourceWords";
import { useKeyNotation } from "./keyNotationSetting";
import { toggleWheel, useWheelState } from "./wheelStore";
import "./KeyChip.css";
import "./WheelButton.css";

/**
 * The Camelot wheel's button is the coloured key chip itself (Track details' key, the key in the
 * player bar's facts line): pressing the key opens the wheel. There is no separate ring or
 * "Wheel" button. It is only a button: the popover it opens is the one `WheelPopoverHost`
 * mounts, which both places open (BAR-5). A track with no key shows a muted dash in the same
 * button, so the wheel (and its "Match on Beatport") is still one press away.
 */
export function WheelButton({
  source = "details",
  keyName,
  keySource,
}: {
  /** Which surface opened the wheel; the popover lays itself out by it. */
  source?: "details" | "player";
  /** The track's key, as written (Camelot or classic): drawn as its Camelot chip, and named in the button. */
  keyName?: string | null;
  /** Whose key it is (DEC-324): draws the chip's "✓" or "?" after the code, as a KeyChip does. */
  keySource?: KeySource | null;
} = {}) {
  const { open } = useWheelState();
  const notation = useKeyNotation();
  const text = (keyName ?? "").trim();
  const code = camelotOf(text);
  const words = code && keySource ? KEY_SOURCE_WORDS[keySource] : null;
  const name = text ? `Show ${code ?? text} on the Camelot wheel` : "Camelot wheel";
  // The button's name is its aria-label (content is not read), so whose key it is goes in it.
  const label = words ? `${name}, ${words}` : name;
  return (
    <span className="cp-wheel-button">
      <Hint text={name} inline>
        <button
          type="button"
          className={`key-chip ${code ? `key-chip--${code} ` : ""}${code && keySource ? "key-chip--marked " : ""}key-chip--button cp-data`}
          data-wheel-opener=""
          aria-label={label}
          aria-haspopup="dialog"
          aria-expanded={open}
          onClick={() => toggleWheel(source)}
        >
          {code ? keyLabel(code, notation) : text || "—"}
          {code && keySource && <KeyMark source={keySource} />}
        </button>
      </Hint>
    </span>
  );
}
