/**
 * What the first run remembers (RUN-2, DEC-207, Get started guide).
 *
 * Each flag is in its own localStorage key and read and written in a try/catch: storage can be
 * disabled or full, and the app must start without it. Storage that cannot be read means the
 * guide does not open by itself, as the old tour did, so a profile that cannot remember is not
 * asked again at every start.
 */
import type { GuideData } from "./guide/guideData";

/** The old tour's key, kept: set, it means the guide is finished, or the person has used CuePoint since before it. */
const ONBOARDING_KEY = "cuepoint-onboarding-complete";
/** The update note's flag (DEC-207); Phase 16's "What's new" takes over from the next update. */
const NOTE_KEY = "cuepoint-phase14-note-seen";
/** The Get started guide's own progress, as JSON (see `guideData.ts`). */
const GUIDE_KEY = "cuepoint-guide";

function read(key: string): string | null | undefined {
  try {
    return localStorage.getItem(key);
  } catch {
    return undefined;
  }
}

function write(key: string, value = "1"): void {
  try {
    localStorage.setItem(key, value);
  } catch {
    // Not remembered; it will be asked again at the next start.
  }
}

/** True on a fresh install, and for anyone who has not finished or skipped the guide, when storage can say so. */
export function shouldShowOnboarding(): boolean {
  const stored = read(ONBOARDING_KEY);
  return stored !== undefined && stored !== "1";
}

/** True once the guide is finished, or the person had finished the old tour: the sidebar entry is gone. */
export function onboardingComplete(): boolean {
  return read(ONBOARDING_KEY) === "1";
}

export function markOnboardingDone(): void {
  write(ONBOARDING_KEY);
}

/**
 * True for someone who finished the old tour and has not seen the note: the
 * first start of this version. A new user has not finished a tour at all, and
 * has just been through the new guide.
 */
export function phase14NoteDue(): boolean {
  return read(ONBOARDING_KEY) === "1" && read(NOTE_KEY) === null;
}

export function markPhase14NoteSeen(): void {
  write(NOTE_KEY);
}

/** The guide's stored progress as text, or null when none (or unreadable). */
export function readGuideJson(): string | null {
  return read(GUIDE_KEY) ?? null;
}

export function writeGuideJson(data: GuideData): void {
  write(GUIDE_KEY, JSON.stringify(data));
}
