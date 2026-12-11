/**
 * The Plain font setting (R1): Inter on buttons, tabs, chips, labels and the sidebar, while page
 * titles, dialog titles and the logo stay pixel. Off until chosen.
 *
 * Kept as the row density is (`rowDensity.ts`): a renderer preference under one key, read through
 * one hook so a change shows everywhere at once. On is written on the page (`data-font="plain"`),
 * where `tokens.css` points `--font-control` and `--font-voice` at the data face; off is no
 * attribute. `main.tsx` applies it at start, and `index.html` once more before the first paint.
 * Storage that throws reads as off and forgets the choice rather than breaking the page.
 */
import { useSyncExternalStore } from "react";

export const PLAIN_FONT_STORAGE_KEY = "cuepoint-plain-font";

function parse(raw: string | null): boolean {
  return raw === "true";
}

/** The stored choice; off when none was made or storage refuses to be read. */
export function loadPlainFont(): boolean {
  try {
    return parse(localStorage.getItem(PLAIN_FONT_STORAGE_KEY));
  } catch {
    return false;
  }
}

function applyAttribute(plain: boolean): void {
  if (typeof document === "undefined") return;
  if (plain) document.documentElement.dataset.font = "plain";
  else delete document.documentElement.dataset.font;
}

const listeners = new Set<() => void>();

/** What this window chose, kept when storage refuses to remember it. */
let current: boolean | null = null;

function snapshot(): boolean {
  if (current === null) current = loadPlainFont();
  return current;
}

/** Applied once at start, from what is stored. */
export function applyPlainFont(): void {
  current = loadPlainFont();
  applyAttribute(current);
}

/** Set the font everywhere, and remember it where storage allows. */
export function savePlainFont(plain: boolean): void {
  current = plain;
  applyAttribute(plain);
  try {
    if (plain) localStorage.setItem(PLAIN_FONT_STORAGE_KEY, "true");
    else localStorage.removeItem(PLAIN_FONT_STORAGE_KEY);
  } catch {
    // Not remembered across a restart; still applied for this session.
  }
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  const onStorage = (event: StorageEvent) => {
    // A null key is `localStorage.clear()` elsewhere: read what is left.
    if (event.key !== null && event.key !== PLAIN_FONT_STORAGE_KEY) return;
    current = event.key === null ? loadPlainFont() : parse(event.newValue);
    applyAttribute(current);
    listener();
  };
  window.addEventListener("storage", onStorage);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", onStorage);
  };
}

/** Forget what this window has read, so the next read is from storage (tests). */
export function resetPlainFontForTests(): void {
  current = null;
}

/** Whether the Plain font is on, and a way to change it everywhere at once. */
export function usePlainFont(): [boolean, (plain: boolean) => void] {
  const plain = useSyncExternalStore(subscribe, snapshot, snapshot);
  return [plain, savePlainFont];
}
