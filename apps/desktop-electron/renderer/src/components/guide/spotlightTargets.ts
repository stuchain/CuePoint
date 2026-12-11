/**
 * Show me: which real control each step points at, and the store that asks for the spotlight.
 *
 * The targets are found on the page by what they are called, not by a hook the pages would have
 * to carry. A page kept alive but hidden (KeptPages) is passed over: only a control on screen counts.
 */
import { useSyncExternalStore } from "react";

import { MATCH_TICKED_LABEL } from "../../screens/clean/match/matchPlaylists";
import { isShown } from "../shell/detailsToggle";
import { inHiddenPage } from "../shell/pageActive";
import type { GuideStepId } from "./guideSteps";

export interface ShowMeTarget {
  /** The page to open first, or null when the control is on every page. */
  path: string | null;
  tip: { title: string; text: string };
  /** What is said when the control is not on screen. */
  missing: string;
  find: () => HTMLElement | null;
}

/** The first control on screen whose text is `text` (and, when given, that matches `within`). */
function buttonCalled(text: string, within?: string): HTMLElement | null {
  const scope: ParentNode = within ? (document.querySelector(within) ?? document) : document;
  for (const button of scope.querySelectorAll<HTMLElement>("button")) {
    if (button.textContent?.trim() !== text) continue;
    if (inHiddenPage(button) || !isShown(button)) continue;
    return button;
  }
  return null;
}

function shown(selector: string): HTMLElement | null {
  for (const element of document.querySelectorAll<HTMLElement>(selector)) {
    if (!inHiddenPage(element) && isShown(element)) return element;
  }
  return null;
}

export const SHOW_ME: Partial<Record<GuideStepId, ShowMeTarget>> = {
  import: {
    path: "/library",
    tip: { title: "Import a Rekordbox file", text: "Press this and choose the .xml file Rekordbox saved." },
    missing: "Open the Library first",
    find: () => buttonCalled("Import a Rekordbox file…", ".library-header"),
  },
  "sign-in": {
    path: null,
    tip: {
      title: "Beatport sign-in",
      text: "This says whether you are signed in. Signed out, matching and Discover do not work.",
    },
    missing: "Beatport's sign-in shows in the status strip at the bottom",
    find: () => shown(".cp-status__beatport"),
  },
  match: {
    path: "/clean",
    tip: {
      title: "Press Match",
      text: "Tick a playlist, then press this. Matching runs in the background, so you can keep working.",
    },
    missing: "Open Clean first",
    find: () => buttonCalled(MATCH_TICKED_LABEL),
  },
  check: {
    path: "/clean",
    tip: { title: "Next to check", text: "Jumps to the next track waiting for your decision." },
    missing: "Open Clean first",
    find: () => buttonCalled("Next to check"),
  },
  sync: {
    path: "/clean",
    tip: {
      title: "Sync to files",
      text: "Puts the confirmed values into your music files. You see every change first, and you can undo it.",
    },
    missing: "Open Clean first",
    find: () => buttonCalled("Sync to files…"),
  },
};

let asked: GuideStepId | null = null;
const listeners = new Set<() => void>();

function emit(): void {
  for (const listener of [...listeners]) listener();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** Ask for the spotlight on a step's control. */
export function showMe(id: GuideStepId): void {
  if (!SHOW_ME[id]) return;
  asked = id;
  emit();
}

export function endShowMe(): void {
  if (asked === null) return;
  asked = null;
  emit();
}

export function useShowMe(): GuideStepId | null {
  return useSyncExternalStore(subscribe, () => asked, () => null);
}
