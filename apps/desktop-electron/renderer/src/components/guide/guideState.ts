/**
 * The guide's small store: whether the panel is open, and what it remembers.
 *
 * Plain module state read through `useSyncExternalStore`, as the queue's open flag is, because
 * the panel (right column), the sidebar entry and Help › Getting started all need it. The
 * guide opens by itself on a fresh install; Hide closes it, and it comes back from the sidebar
 * entry or Help. Someone who finished the old tour never sees it open by itself.
 */
import { useSyncExternalStore } from "react";

import { closeQueue } from "../player/queuePanelState";
import {
  markOnboardingDone,
  markPhase14NoteSeen,
  onboardingComplete,
  readGuideJson,
  shouldShowOnboarding,
  writeGuideJson,
} from "../firstRunMemory";
import { EMPTY_GUIDE, parseGuideData, type GuideData } from "./guideData";
import { skipAllIds, type GuideStepId } from "./guideSteps";

let data: GuideData = parseGuideData(readGuideJson());
let open = shouldShowOnboarding() && !data.hidden && !data.done;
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

function change(patch: Partial<GuideData>): void {
  const next = { ...data, ...patch };
  if (JSON.stringify(next) === JSON.stringify(data)) return;
  data = next;
  writeGuideJson(data);
  emit();
}

/** The sidebar entry's class: what Hide hands focus to. */
export const GUIDE_ENTRY_CLASS = "cp-guide-entry";

/** Moves focus to the sidebar entry, if there is one; the panel's Hide button is gone by then. */
export function focusGuideEntry(): void {
  document.querySelector<HTMLElement>(`.${GUIDE_ENTRY_CLASS}`)?.focus();
}

export function useGuideOpen(): boolean {
  return useSyncExternalStore(subscribe, () => open, () => false);
}

export function useGuideData(): GuideData {
  return useSyncExternalStore(subscribe, () => data, () => EMPTY_GUIDE);
}

/** The sidebar entry shows until the guide is finished, and never for someone who had finished the old tour. */
export function useGuideEntryShown(): boolean {
  return useSyncExternalStore(
    subscribe,
    () => !data.done && !onboardingComplete(),
    () => false,
  );
}

/**
 * Asked for by hand (the sidebar entry, Help › Getting started): the queue, which would win the
 * column, is closed so that what was asked for shows. The guide's own first opening does not call this.
 */
export function openGuide(): void {
  closeQueue();
  if (open) return;
  open = true;
  change({ hidden: false });
  emit();
}

export function closeGuide(): void {
  if (!open) return;
  open = false;
  change({ hidden: true });
  emit();
}

export function skipGuideStep(id: GuideStepId): void {
  if (id === "import" || data.skipped.includes(id)) return;
  change({ skipped: [...data.skipped, id] });
}

/** Marks every step but Import skipped; Import stays, because nothing works without a library. */
export function skipAllGuideSteps(): void {
  change({ skipped: skipAllIds() });
}

export function chooseGuidePlaylist(id: number | null): void {
  change({ playlist: id });
}

export function markSeenInRekordbox(): void {
  change({ seen: true });
}

/** A Sync to files finished and wrote `files` files. */
export function recordGuideSync(files: number): void {
  if (files > 0) change({ synced: files });
}

/** All six steps are done or skipped: the entry goes, and the guide is never opened by itself again. */
export function finishGuide(): void {
  if (data.done) return;
  markOnboardingDone();
  markPhase14NoteSeen();
  change({ done: true });
}

/**
 * Reads what storage remembers and decides whether the guide opens: at the start of the app, once.
 * The store also reads it when this module loads, so a part rendered alone has a state; the app
 * asks again as it mounts, so a second mount in one page (a test) starts from storage too.
 */
export function initGuide(): boolean {
  data = parseGuideData(readGuideJson());
  open = shouldShowOnboarding() && !data.hidden && !data.done;
  emit();
  return open;
}

/** Back to what storage remembers, for tests. */
export const resetGuideForTests = initGuide;
