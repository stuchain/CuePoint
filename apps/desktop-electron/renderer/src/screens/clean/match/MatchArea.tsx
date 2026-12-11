/**
 * The Match area (C14, C22, D13, F2 B).
 *
 * Row 1 is the step bar (`MatchStepBar.tsx`): Pick playlists, Match, Check, Sync and Reload Tag, the
 * dropdown that names what a review checks, and **Past matches** at the right. Row 2 is, in the
 * playlists, the page's search (where the Library's sits, C223) and the step's action; in Past
 * matches, its search; in a review of a playlist or the whole library, what is left (S5 A). A review
 * is a view inside Pick playlists: **Pick playlists** returns to the list, which kept its scroll and its
 * ticks (its pane is hidden, not unmounted).
 *
 * A match that finishes opens the review of the first playlist it was started on, and so do
 * Review on a row, Open on a past search and the Inspector's link. What a review shows is a
 * playlist, a run (its resumes included) or, from the Inspector's link, every matched track. A tick
 * is the person's decision to sync a track; nothing is written to a value or a file until Sync.
 */
import { Activity, useCallback, useEffect, useRef, useState } from "react";

import type { CleanPlaylistStatus, MatchRun } from "../../../api/cuepointBridge.types";
import { SearchField } from "../../../components/SearchField";
import { usePageSearch } from "../../../components/usePageSearch";
import { useShellCommand } from "../../../components/shell/shellCommands";
import { formatAgo } from "../../../format/relativeTime";
import { useLocation } from "react-router-dom";
import { cleanReviewOpening, type CleanOpening } from "../cleanLink";
import type { CleanMatch } from "../useCleanMatch";
import { PastSearches } from "./PastSearches";
import { MatchSteps } from "./MatchStepBar";
import { PlaylistsView } from "./PlaylistsView";
import { ReviewTab } from "./ReviewTab";
import { WhatsLeft, type LeftKind } from "./WhatsLeft";
import type { MatchChoice } from "./matchPlaylists";
import { runSelection } from "./matchScope";
import { runsOwnJob, whatLine } from "./pastSearchWords";
import type { CleanPlaylistsState } from "./useCleanPlaylists";
import { WHOLE_LIBRARY_NAME } from "./useCleanPlaylists";
import type { ReviewSource } from "./useMatchReview";
import { loadMatchTab, saveMatchTab, type MatchTab, type MatchView } from "./matchTab";
import { matchSteps } from "./matchSteps";
import type { ReviewShow } from "./reviewList";
import "./match.css";

export type { MatchTab, MatchView };

/** One playlist (or, with null, the whole library) to open a review for. */
export interface ReviewTarget {
  playlistId: number | null;
  name: string;
}

/**
 * Reviews opened from outside the area (a match that finished, the toast's Review). Only the first
 * target is shown, since a review is one view; the others are one Review button away on their
 * rows. Applied once per `token`, as a track the Library opens is.
 */
export interface ReviewOpening {
  token: string;
  targets: ReviewTarget[];
}

/** The review being shown. */
interface Reviewing {
  /** Which opening this is, so a review opened again starts clean. */
  key: string;
  source: ReviewSource;
  name: string;
  /** A track to open the panel on once the table is read (the Inspector's link). */
  trackId?: number;
  /** What it opens on: Match opens on "To check only" when tracks wait (D17); "no match" from what's left. */
  show?: ReviewShow;
}

interface MatchAreaProps {
  onHealthChanged: () => void;
  /** A track the Library asked to open (CLEAN-13): the library's review, on that track. */
  focus?: CleanOpening | null;
  /** The page's matching: running state, how many ended, and resuming. */
  match: CleanMatch;
  /** The Playlists view's rows. */
  playlists: CleanPlaylistsState;
  /** Match what is ticked; the page starts the run. */
  onMatch: (choice: MatchChoice) => void;
  /** Reviews opened from the page (a match that finished, the toast's Review). */
  reviewOpening?: ReviewOpening | null;
  /** The opening has been used, so coming back to this tab does not apply it again. */
  onReviewOpened?: () => void;
  /** What is showing, and whether a review's panel is open, said up so a match that ends knows where it may land. */
  onViewChange?: (view: { tab: MatchView; panelOpen: boolean }) => void;
  /**
   * How many tracks wait for a decision, once Health is read (null before). Above zero, Match opens
   * on that list, with "To check only" on, instead of on the playlists (D17, M507).
   */
  toCheck?: number | null;
  /** When the library was imported (ISO), for "Last import 3 days ago" in what's left. */
  importedAt?: string | null;
  /** Whether Beatport is signed in (null: not known): Match reads "Sign in to match" while signed out (F4 B). */
  signedIn?: boolean | null;
  /** Start the Beatport sign-in. */
  onSignIn?: () => void;
  signInBusy?: boolean;
  signInProblem?: string | null;
}

export function MatchArea({
  onHealthChanged,
  focus = null,
  match,
  playlists,
  onMatch,
  reviewOpening = null,
  onReviewOpened,
  onViewChange,
  toCheck = null,
  importedAt = null,
  signedIn = null,
  onSignIn,
  signInBusy = false,
  signInProblem = null,
}: MatchAreaProps) {
  const [tab, setTab] = useState<MatchTab>(loadMatchTab);
  const [review, setReview] = useState<Reviewing | null>(null);
  const openings = useRef(0);
  const [panelOpen, setPanelOpen] = useState(false);
  // What the open review tells the step bar: how many are ticked and whether its Sync window is open.
  const [reviewState, setReviewState] = useState({ ticked: 0, syncOpen: false });
  // The review last shown, so Check can go back to it; the tokens are one per request.
  const lastTarget = useRef<{ source: ReviewSource; name: string } | null>(null);
  const requests = useRef(0);
  const [syncRequest, setSyncRequest] = useState<string | undefined>(undefined);
  const [tickRequest, setTickRequest] = useState<{ playlistId: number | null; token: string } | null>(null);
  // The one search of the row filters the list shown; each list keeps its own text.
  const [filter, setFilter] = useState("");
  const [pastText, setPastText] = useState("");
  // How many past matches there are (null until read): the search waits for one (M150).
  const [pastCount, setPastCount] = useState<number | null>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  // Panes already opened stay mounted (hidden) when another is shown, so coming back finds the
  // same scroll and ticks. A pane never opened is not drawn.
  const [opened, setOpened] = useState<ReadonlySet<MatchTab>>(new Set());
  if (!opened.has(tab)) setOpened(new Set([...opened, tab]));
  const view: MatchView = review ? "review" : tab;
  useEffect(() => {
    onViewChange?.({ tab: view, panelOpen: view === "review" && panelOpen });
  }, [onViewChange, panelOpen, view]);
  usePageSearch(review ? undefined : searchRef);

  // Where the Playlists step draws its action: the area's one toolbar (D17).
  const [actionHost, setActionHost] = useState<HTMLElement | null>(null);

  // Once Health says tracks wait, Match opens on them, unless something else already opened or the
  // person has chosen a tab. Decided once per visit, so going back to the playlists stays there.
  const decided = useRef(false);

  const closeReview = useCallback(() => {
    setReview(null);
    setPanelOpen(false);
    setReviewState({ ticked: 0, syncOpen: false });
  }, []);

  /** Pick playlists or Past matches: also the way out of a review, which belongs to Playlists. */
  const chooseTab = useCallback(
    (id: string) => {
      decided.current = true;
      const next: MatchTab = id === "past" ? "past" : "playlists";
      setTab(next);
      saveMatchTab(next);
      closeReview();
    },
    [closeReview],
  );

  /** Show this review, replacing any other. */
  const showReview = useCallback((entry: { source: ReviewSource; name: string; trackId?: number; show?: ReviewShow }) => {
    decided.current = true;
    openings.current += 1;
    lastTarget.current = { source: entry.source, name: entry.name };
    setReview({ ...entry, key: String(openings.current) });
    setPanelOpen(false);
    setReviewState({ ticked: 0, syncOpen: false });
  }, []);

  // A link that names a review or the list (the Get started guide): the page's own location, once
  // per navigation. It comes before the effect below so that it, not "what waits", decides.
  const location = useLocation();
  const linkToken = useRef<string | null>(null);
  useEffect(() => {
    const asked = cleanReviewOpening(location);
    if (!asked || linkToken.current === asked.token) return;
    linkToken.current = asked.token;
    if (asked.target) {
      showReview({ source: { playlistId: asked.target.playlistId }, name: asked.target.name });
    } else {
      chooseTab("playlists");
    }
  }, [chooseTab, location, showReview]);

  useEffect(() => {
    if (decided.current || toCheck === null) return;
    decided.current = true;
    if (toCheck > 0 && tab === "playlists" && !focus && !reviewOpening) {
      showReview({ source: {}, name: WHOLE_LIBRARY_NAME, show: "to_check" });
    }
  }, [focus, reviewOpening, showReview, tab, toCheck]);

  // The Inspector's link: the library's review, on that track.
  const focusToken = useRef<string | null>(null);
  useEffect(() => {
    if (!focus || focusToken.current === focus.token) return;
    focusToken.current = focus.token;
    showReview({ source: {}, name: WHOLE_LIBRARY_NAME, trackId: focus.trackId });
  }, [focus, showReview]);

  // Reviews opened from the page: a match that finished, or the toast's Review.
  const openingToken = useRef<string | null>(null);
  useEffect(() => {
    if (!reviewOpening || openingToken.current === reviewOpening.token) return;
    openingToken.current = reviewOpening.token;
    const first = reviewOpening.targets[0];
    if (first) {
      showReview({ source: first.playlistId === null ? {} : { playlistId: first.playlistId }, name: first.name });
    }
    onReviewOpened?.();
  }, [onReviewOpened, reviewOpening, showReview]);

  /** Review, on a row: that playlist's tracks; null is the whole library. */
  const reviewPlaylist = useCallback(
    (picked: CleanPlaylistStatus | null) => {
      showReview(
        picked ? { source: { playlistId: picked.id }, name: picked.name } : { source: {}, name: WHOLE_LIBRARY_NAME },
      );
    },
    [showReview],
  );

  /** Open, from Past searches: that run's tracks, all of them. */
  const openRun = useCallback(
    (picked: MatchRun) => {
      showReview({ source: { jobId: picked.job_id }, name: picked.label ?? whatLine(picked) });
    },
    [showReview],
  );

  const resumeRun = useCallback(
    (picked: MatchRun) => {
      if (picked.resume_job_id) match.resume(picked.resume_job_id);
    },
    [match],
  );

  const matchAgain = useCallback(
    (picked: MatchRun) => {
      match.start("rematch-run", runSelection(picked.job_id), true, picked.label ?? undefined);
    },
    [match],
  );

  const shown = (visible: boolean) => (visible ? "visible" : "hidden");
  const nextToken = () => {
    requests.current += 1;
    return String(requests.current);
  };

  // File → Sync to files…: the step bar's Sync step (hidden Activity turns this listener off).
  const syncToFiles = useCallback(() => {
    if (review && reviewState.ticked > 0) {
      requests.current += 1;
      setSyncRequest(String(requests.current));
    }
  }, [review, reviewState.ticked]);
  useShellCommand("sync-to-files", syncToFiles);

  // Check: back to the last review, else the whole library (on the tracks that wait, if any do).
  const checkAgain = () => {
    const last = lastTarget.current;
    // A playlist that is gone (a reimport) has nothing to go back to: the whole library instead.
    const gone =
      last?.source.playlistId !== undefined &&
      playlists.data !== null &&
      playlists.data !== undefined &&
      !playlists.data.playlists.some((entry) => entry.id === last.source.playlistId);
    if (last && !gone) showReview(last);
    else showReview({ source: {}, name: WHOLE_LIBRARY_NAME, show: (toCheck ?? 0) > 0 ? "to_check" : "all" });
  };

  // What a review of a playlist or the whole library can say: the dropdown, and what is left.
  const ownReview = review && review.source.jobId === undefined ? review : null;
  const checking = (() => {
    if (!ownReview) return null;
    const current = ownReview.source.playlistId;
    const options = [
      { value: "all", label: WHOLE_LIBRARY_NAME },
      ...(playlists.data?.playlists ?? [])
        .filter((entry) => entry.track_count > 0 || entry.id === current)
        .map((entry) => ({ value: String(entry.id), label: entry.name })),
    ];
    // A playlist that is not in the list (gone after a reimport, or not read yet) is its own option,
    // so the Select never shows another playlist's name.
    if (current !== undefined && !options.some((option) => option.value === String(current))) {
      options.push({ value: String(current), label: ownReview.name });
    }
    return {
      value: current === undefined ? "all" : String(current),
      options,
      onChoose: (value: string) => {
        const picked = playlists.data?.playlists.find((entry) => String(entry.id) === value) ?? null;
        reviewPlaylist(picked);
      },
    };
  })();
  const leftCounts = ownReview
    ? ownReview.source.playlistId === undefined
      ? playlists.data?.whole_library
      : playlists.data?.playlists.find((entry) => entry.id === ownReview.source.playlistId)
    : undefined;
  const goLeft = (kind: LeftKind) => {
    if (!ownReview) return;
    const { source, name } = ownReview;
    if (kind === "not_matched") {
      // The list may be filtered by text that hides the ticked playlist: clear it.
      setFilter("");
      setTickRequest({ playlistId: source.playlistId ?? null, token: nextToken() });
      chooseTab("playlists");
    } else if (kind === "unsaved") {
      setSyncRequest(nextToken());
    } else {
      showReview({ source, name, show: kind === "waiting" ? "to_check" : "no_match" });
    }
  };
  const leftShown = ownReview !== null && leftCounts !== undefined;
  const searchShown = !review && (tab !== "past" || pastCount !== 0);

  return (
    <div className="match-area">
      {/* Row 1 (F2 B): the step bar, what is checked, and Past matches at the right. */}
      <div className="cp-toolbar match-area__row match-area__steps">
        <MatchSteps
          steps={matchSteps(view, match.matching, view === "review" && reviewState.syncOpen)}
          onPick={() => chooseTab("playlists")}
          onCheck={checkAgain}
          onSync={review && reviewState.ticked > 0 ? () => setSyncRequest(nextToken()) : null}
          checking={checking}
          pastShown={view === "past"}
          onPast={() => chooseTab(view === "past" ? "playlists" : "past")}
        />
      </div>
      {/* Row 2: the search and the step's action; or, in a review, what is left (S5 A). */}
      {(searchShown || leftShown) && (
        <div className="cp-toolbar match-area__row">
          {searchShown && (
            <SearchField
              ref={searchRef}
              thing={tab === "past" ? "past matches" : "playlists"}
              label={tab === "past" ? "Search past matches" : "Filter playlists"}
              className="match-area__search"
              value={tab === "past" ? pastText : filter}
              onValueChange={tab === "past" ? setPastText : setFilter}
            />
          )}
          {searchShown && tab === "playlists" && <div className="match-area__actions" ref={setActionHost} />}
          {ownReview && leftCounts && leftShown && (
            <WhatsLeft counts={leftCounts} onGo={goLeft} ticked={reviewState.ticked} lastImport={importedAt ? formatAgo(importedAt) : ""} />
          )}
        </div>
      )}

      <div className="match-area__body">
        {opened.has("playlists") && (
          <Activity mode={shown(!review && tab === "playlists")}>
            <PlaylistsView
              data={playlists.data}
              error={playlists.error}
              onRetry={playlists.reload}
              loading={playlists.loading}
              filter={filter}
              matching={match.matching}
              onMatch={onMatch}
              onReview={reviewPlaylist}
              secondsLeft={match.secondsLeft}
              progress={match.progress}
              onStop={match.stop}
              actionHost={actionHost}
              active={!review && tab === "playlists"}
              tickRequest={tickRequest}
              signedIn={signedIn}
              onSignIn={onSignIn}
              signInBusy={signInBusy}
              signInProblem={signInProblem}
              onSynced={() => {
                playlists.reload();
                onHealthChanged();
              }}
            />
          </Activity>
        )}
        {review && (
          <ReviewTab
            key={review.key}
            source={review.source}
            name={review.name}
            version={match.ended + match.started}
            matching={match.matching}
            onPanelChange={setPanelOpen}
            onChanged={onHealthChanged}
            initialTrackId={review.trackId}
            initialShow={review.show}
            syncRequest={syncRequest}
            onState={setReviewState}
          />
        )}
        {opened.has("past") && (
          <Activity mode={shown(!review && tab === "past")}>
            <PastSearches
              search={pastText}
              version={match.ended + match.started}
              matching={match.matching}
              openId={review?.source.jobId ?? null}
              onOpen={openRun}
              onResume={resumeRun}
              onMatchAgain={matchAgain}
              onGoToPlaylists={() => chooseTab("playlists")}
              onDeleted={(ids, runs) => {
                // A review of a run that no longer exists has nothing to read. The run is its root
                // job and its resumes, so a review is matched to the runs, not only to the ids sent.
                const opened = review?.source.jobId;
                if (opened && (ids.includes(opened) || runsOwnJob(runs, opened))) closeReview();
                // Check must not go back to a run that was deleted.
                const last = lastTarget.current?.source.jobId;
                if (last && (ids.includes(last) || runsOwnJob(runs, last))) lastTarget.current = null;
              }}
              onCount={setPastCount}
            />
          </Activity>
        )}
      </div>
    </div>
  );
}
