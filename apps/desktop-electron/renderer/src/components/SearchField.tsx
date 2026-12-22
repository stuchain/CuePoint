import { forwardRef, useImperativeHandle, useRef, useState, type InputHTMLAttributes } from "react";
import { useLayerStack } from "../hooks/useLayerStack";
import { useFitPlaceholder } from "./fitPlaceholder";
import { CloseButton } from "./CloseButton";
import { PixelIcon } from "./PixelIcon";
import "./SearchField.css";

interface SearchFieldProps
  extends Omit<InputHTMLAttributes<HTMLInputElement>, "type" | "value" | "onChange" | "placeholder"> {
  /** What is searched, as a plain noun phrase ("tracks", "Collections"). The placeholder reads "Search <thing>…". */
  thing: string;
  value: string;
  /** Called with the new text; the clear × calls it with "". */
  onValueChange: (value: string) => void;
  /** Called after the × cleared the field (to give focus back, or run the empty search). */
  onClear?: () => void;
  /** Overrides the accessible name; it is "Search <thing>" otherwise. */
  label?: string;
  /** Overrides the placeholder; it is "Search <thing>…" otherwise. The accessible name does not change. */
  placeholder?: string;
  /**
   * Shortens the placeholder to "Search…" when the box is too narrow for the full hint, so it is
   * never cut mid-word (the hint is `placeholder` or "Search <thing>…").
   */
  fitPlaceholder?: boolean;
  /**
   * For a field that is the whole point of its dialog (the global search): Escape closes the
   * dialog straight away instead of clearing the text first.
   */
  escapeClosesDialog?: boolean;
}

/** The placeholder of every search field: "Search <thing>…". */
export function searchPlaceholder(thing: string): string {
  return `Search ${thing}…`;
}

/**
 * The one search field: a search icon at the left, the placeholder "Search <thing>…", and a
 * clear × at the right while there is text (the browser's own clear is hidden, so every field
 * clears the same way). Escape inside the field also clears it.
 */
export const SearchField = forwardRef<HTMLInputElement, SearchFieldProps>(function SearchField(
  {
    thing,
    value,
    onValueChange,
    onClear,
    label,
    placeholder,
    fitPlaceholder = false,
    escapeClosesDialog = false,
    className = "",
    onKeyDown,
    onFocus,
    onBlur,
    ...rest
  },
  ref,
) {
  const input = useRef<HTMLInputElement>(null);
  useImperativeHandle(ref, () => input.current as HTMLInputElement);
  const hint = placeholder ?? searchPlaceholder(thing);
  useFitPlaceholder(input, hint, fitPlaceholder);
  // While the field has focus and text, it is the newest layer: Escape clears it, and a dialog
  // around it stays open (A1). Without focus it holds nothing, so Escape still closes the dialog.
  const [focused, setFocused] = useState(false);
  // It claims Escape only: Enter still presses the dialog's main button, and Tab stays in the dialog.
  useLayerStack(!escapeClosesDialog && focused && value !== "", { escapeOnly: true });
  const clear = () => {
    onValueChange("");
    // The × is drawn only while there is text, so pressing it would drop focus to the page.
    input.current?.focus();
    onClear?.();
  };
  return (
    <div className={`cp-search-field ${className}`.trim()}>
      <span className="cp-search-field__icon" aria-hidden>
        <PixelIcon name="search" size="sm" />
      </span>
      <input
        ref={input}
        type="search"
        className="cp-search-field__input"
        aria-label={label ?? `Search ${thing}`}
        placeholder={hint}
        value={value}
        autoComplete="off"
        spellCheck={false}
        onChange={(event) => onValueChange(event.target.value)}
        onFocus={(event) => {
          setFocused(true);
          onFocus?.(event);
        }}
        onBlur={(event) => {
          setFocused(false);
          onBlur?.(event);
        }}
        onKeyDown={(event) => {
          onKeyDown?.(event);
          if (event.defaultPrevented) return;
          if (event.key === "Escape" && value !== "" && !escapeClosesDialog) {
            event.preventDefault();
            event.stopPropagation();
            clear();
          }
        }}
        {...rest}
      />
      {value !== "" && (
        <CloseButton aria-label="Clear search" onClick={clear} />
      )}
    </div>
  );
});
