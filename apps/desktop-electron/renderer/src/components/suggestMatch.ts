import { foldForSearch } from "../format/foldForSearch";
import type { Suggestion } from "./SuggestInput";

/** The suggestions a typed text leaves: every one it appears in, any case, as a native list did. */
export function matchSuggestions(
  suggestions: readonly Suggestion[],
  typed: string,
): Suggestion[] {
  const needle = foldForSearch(typed.trim());
  const found = suggestions.filter(
    (item) =>
      item.value !== "" &&
      (needle === "" ||
        foldForSearch(item.value).includes(needle) ||
        foldForSearch(item.label).includes(needle)),
  );
  // Only the text itself left: nothing more to offer, and no list over what is below.
  if (found.length === 1 && foldForSearch(found[0]!.value) === needle) return [];
  return found;
}
