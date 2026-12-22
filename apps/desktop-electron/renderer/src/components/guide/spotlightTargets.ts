/**
 * Show me: which real control each step points at, and the store that asks for the spotlight.
 *
 * The targets are found on the page by what they are called, not by a hook the pages would have
 * to carry. A page kept alive but hidden (KeptPages) is passed over: only a control on screen counts.
 */
import { useSyncExternalStore } from "react";

import { MATCH_TICKED_LABEL, SIGN_IN_TO_MATCH_LABEL } from "../../screens/clean/match/matchPlaylists";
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
  /** The tip to show instead of `tip` for the control `find` returned, when it is a stand-in (G1). */
  tipFor?: (found: HTMLElement) => { title: string; text: string } | null;
}

/** The first control on screen, outside the guide, whose text is `text` (and, when given, that matches `within`). */
function buttonCalled(text: string, within?: string): HTMLElement | null {
  const scope: ParentNode = within ? (document.querySelector(within) ?? document) : document;
  for (const button of scope.querySelectorAll<HTMLElement>("button")) {
    if (button.textContent?.trim() !== text) continue;
    // The guide panel has buttons named like a page's ("Sign in to match"): never point at those (G1).
    if (button.closest(".cp-guide")) continue;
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
      text: "This shows whether you are signed in. Signed out, press Sign in to Beatport here: matching and Discover need it.",
    },
    missing: "Beatport's sign-in shows in the status strip at the bottom",
    // The strip's own button when it has one (a Sign in), else the words that say where you stand.
    find: () => shown(".cp-status__sign-in") ?? shown(".cp-status__beatport"),
  },
  match: {
    path: "/clean",
    tip: {
      title: "Press Match",
      text: "Tick a playlist, then press this. Matching runs in the background, so you can keep working.",
    },
    missing: "Open Clean's Playlists first",
    // Signed out, Clean's button reads "Sign in to match" in the Match button's place (G1).
    find: () => buttonCalled(MATCH_TICKED_LABEL) ?? buttonCalled(SIGN_IN_TO_MATCH_LABEL),
    tipFor: (found) =>
      found.textContent?.trim() === SIGN_IN_TO_MATCH_LABEL
        ? {
            title: "Sign in to match",
            text: `You are signed out of Beatport, so matching cannot start. Press this to sign in, then tick a playlist and press ${MATCH_TICKED_LABEL}.`,
          }
        : null,
  },
  check: {
    path: "/clean",
    tip: { title: "Next to check", text: "Jumps to the next track waiting for your decision." },
    missing: "Open a playlist's review in Clean first",
    find: () => buttonCalled("Next to check"),
  },
  sync: {
    path: "/clean",
    tip: {
      title: "Sync to files",
      text: "Puts the confirmed values into your music files. You see every change first, and you can undo it.",
    },
    missing: "Open a playlist's review in Clean first",
    find: () => buttonCalled("Sync to files…"),
  },
};

/** What Show me was asked for: the step, and where to open the page (Clean's review of a playlist, say). */
export interface ShowMeRequest {
  step: GuideStepId;
  /** Router state to open the page with, or undefined to open it plain. */
  state?: Record<string, unknown>;
}

let asked: ShowMeRequest | null = null;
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

/** Ask for the spotlight on a step's control, opening its page with `state` when given. */
export function showMe(step: GuideStepId, state?: Record<string, unknown>): void {
  if (!SHOW_ME[step]) return;
  asked = { step, state };
  emit();
}

export function endShowMe(): void {
  if (asked === null) return;
  asked = null;
  emit();
}

export function useShowMe(): ShowMeRequest | null {
  return useSyncExternalStore(subscribe, () => asked, () => null);
}
