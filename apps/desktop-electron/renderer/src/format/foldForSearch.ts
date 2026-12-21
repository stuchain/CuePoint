/**
 * The comparison form of a name for filtering a list: "Café" and "cafe", "Âme" and "ame" meet.
 * The same fold as the engine's `search_fold` (`core/text_processing.py`), so a filter here and the
 * Library search agree: case-fold, split accents off and drop them, and turn the few letters that
 * are not an accent on another (ø, ł, đ, ð, æ, œ, þ) into what people type for them.
 */
const EXTRA_LETTERS: Record<string, string> = {
  ø: "o",
  ł: "l",
  đ: "d",
  ð: "d",
  æ: "ae",
  œ: "oe",
  þ: "th",
};

export function foldForSearch(text: string | null | undefined): string {
  if (!text) return "";
  return text
    .toLowerCase()
    .replace(/ß/g, "ss")
    .replace(/[øłđðæœþ]/g, (letter) => EXTRA_LETTERS[letter] ?? letter)
    .normalize("NFKD")
    .replace(/\p{M}/gu, "");
}
