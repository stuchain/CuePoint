/**
 * The Library page (LIBRARY-11, then LIBUI-10 / DEC-039).
 *
 * LIBRARY-11 built this as counts and controls, and said in as many words that
 * it was deliberately *not* a track table — Phase 4 would build browsing. This
 * is Phase 4: the page is now the browser. The playlist tree scopes it, the
 * filter bar narrows it, the table shows it a window at a time, and the
 * Inspector says everything about whatever is selected.
 *
 * What did not change is the import and refresh flow: the same job handling,
 * the same DEC-032 preview, and every sentence still from `libraryFormat.ts`.
 * It is compressed into a header (`LibraryHeader`) rather than rewritten,
 * because whether a user understands what a refresh deletes is decided by
 * those words.
 *
 * The page holds one thing — the query — and hands it to everything else. Each
 * part was built to be handed exactly that and nothing more.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  TrackContextMenu,
  type TrackContextMenuItem,
  useToast,
} from "../../components";
import { Loading } from "../../components/Loading";
import { ScreenHeader } from "../../components/shell/ScreenHeader";
import {
  ColumnPicker,
  LIBRARY_TABLE_LAYOUT_KEY,
  TrackTable,
  useColumnLayout,
} from "../../components/table";
import { useInspectorSlot } from "../../components/shell";
import { useReportSelectedTrack } from "../../components/shell/useReportSelectedTrack";
import type {
  BatchSelection,
  CollectionNode,
  EntityKind,
  FilterRuleSet,
  LibraryPlaylistNode,
  LibrarySummary,
  LibraryTrackRow,
  RefreshApplied,
  RefreshDiff,
  TagUsage,
  TrackCreditLinks,
} from "../../api/cuepointBridge.types";
import { FilterBar, type FilterCollectionOption, type FilterSourceOption } from "./FilterBar";
import { LibraryHeader } from "./LibraryHeader";
import { LIBRARY_COLUMNS, LIBRARY_PREVIOUS_DEFAULT_ORDER, type ShownTrackRow } from "./libraryColumns";
import { LibraryPane } from "./LibraryPane";
import { RefreshPreviewDialog } from "./RefreshPreviewDialog";
import { RekordboxExportDialog } from "./RekordboxExportDialog";
import { rekordboxExportBridge } from "../../api/rekordboxExportBridge";
import { LibrarySelectionBar } from "./LibrarySelectionBar";
import { usePageSearch } from "../../components/usePageSearch";
import { NO_COLLECTIONS, NO_SETS, UNDO, couldNot, quoted, removedFrom } from "../../format/words";
import { QUEUE_ACTION_LIMIT, useLibraryPlayback } from "./useLibraryPlayback";
import { TrackDetailPanel } from "./TrackDetailPanel";
import { defaultSortForScope, findByPath, flatten, type PlaylistTreeNode } from "./playlistTree";
import { scopePath } from "./scopePath";
import {
  canReorder,
  defaultSortForCollection,
  findCollection,
  flattenCollections,
  holdsTracks,
  iconForKind,
  isCollection,
  isSet,
  movedPosition,
  rulesOf,
  setPickerNodes,
} from "./collectionTree";
import { NewSetFromDialog } from "./NewSetFromDialog";
import {
  SET_ENTRY_LIMIT,
  newSetMadeLine,
  selectionSource,
  selectionTooLarge,
  setSourceOf,
  type NewSetSource,
} from "./newSetFrom";
import { setScopeNote } from "./setScope";
import { useSetList } from "../prepare/useSetList";
import {
  draggedTracks,
  isTrackDrag,
  setDraggedQuerySelection,
  setDraggedTrackIds,
  type DraggedTracks,
} from "./collectionDrag";
import { PickerDialog, type PickerItem } from "./PickerDialog";
import { SaveSmartDialog, type FolderOption } from "./SaveSmartDialog";
import { TagManagerDialog } from "./TagManagerDialog";
import { smartQuery, type SmartAttachment } from "./smartFilter";
import { deletedLine, mergedLine, type TagPatch } from "./tagManager";
import { describeRule, type ValueNames } from "./filterText";
import { emptyStateFor, type EmptyActionId } from "./libraryEmpty";
import { EmptyState } from "../../components/EmptyState";
import { LibraryEmptyState } from "./LibraryEmptyState";
import { LibraryKeyNote } from "./LibraryKeyNote";
import { LibraryNoKeyNote } from "./LibraryNoKeyNote";
import type { CleanTracks } from "../clean/cleanTracks";
import { LibraryReadyNote } from "./LibraryReadyNote";
import { isReadyNoteOpen, readImportedAt, rememberImport } from "./libraryNoticeMemory";
import type { LibraryOpening, TrackOpening } from "./libraryLink";
import { batchSelection, batchSummary, withShortfall, type BatchAction } from "./libraryBatch";
import { readPositions, restoreTracks } from "./collectionUndo";
import { cleanCapLine, cleanTracksFor } from "./libraryClean";
import { creditsFor } from "./libraryDiscover";
import {
  menuFromGroups,
  favoriteBarItem,
  rateBarItems,
  trackActionGroups,
  type FoldedId,
  type TrackActionGroup,
  type TrackActionGroupId,
} from "./trackActions";
import { targetMarks, targetTagCount } from "./trackMenu";
import { BatchConfirmDialog } from "./BatchConfirmDialog";
import { useLibraryBatch } from "./useLibraryBatch";
import { useLibraryClean } from "./useLibraryClean";
import { useLibraryChanges } from "../../api/libraryChanges";
import {
  LIBRARY_SUMMARY,
  TAGS,
  useOnReadError,
  useReportReadError,
  useSharedRead,
} from "../../api/sharedReads";
import { revealTrack } from "../clean/revealTrack";
import { forgetWaveforms } from "../../components/waveform/waveformCache";
import { useCollectionTree } from "./useCollectionTree";
import { countNoun, formatCount } from "../../format/counts";
import { goTo } from "../../format/words";
import { libraryIdentityOf, useScopeFacts } from "./useScopeFacts";
import { useScopeTotal } from "./useScopeTotal";
import { followJob } from "./followJob";
import { appliedLine, fileName, jobErrorMessage, refreshedWords } from "./libraryFormat";
import { DEFAULT_LIBRARY_QUERY, type LibraryQuery, queryKey } from "./libraryQuery";
import { copySummary, gatherTracksAsText, writeClipboard } from "./trackClipboard";
import { useLibraryPending } from "./useLibraryPending";
import { isSelected, onlySelectedId, selectedRowIndex } from "./trackSelection";
import { useFacet, useFilterVocabulary, useQuickFacets } from "./useFilterVocabulary";
import { keysSources, openSource, withSource } from "./savedScope";
import { sourceKey } from "./filterText";
import { usePlaylistTree } from "./usePlaylistTree";
import { useTrackDetail } from "./useTrackDetail";
import { COPY_LIMIT, useTrackSelection } from "./useTrackSelection";
import { useTrackWindow } from "./useTrackWindow";
import { reportUnexpected } from "../../reporting/reporting";
import "../screens.css";
import "./library.css";
import { NEEDS_DESKTOP, needsDesktopApp, userMessage } from "../../api/userMessage";
import { useTrackPlayMarks } from "../../components/player/playedTracks";

const trackIdOf = (row: LibraryTrackRow) => row.id;

/** How many of a selection's rows a row's menu reads before it opens: one gathering page. */
const MENU_ROWS = 500;
/** What the page is doing, when it is doing something. */
type Busy = null | "importing" | "checking" | "applying";

/**
 * The tracks an organization action will apply to, and how many (DEC-045).
 *
 * Resolved when the menu opens rather than when an entry is chosen, because
 * the two are not always the same tracks: right-clicking a row outside the
 * selection acts on that row, which is the convention every file manager
 * follows and the one a user assumes.
 */
interface BatchTarget {
  selection: BatchSelection;
  count: number;
  /** The one track, when the target is exactly one known track (CLEAN-13). */
  trackId?: number | null;
}

/** What the page's picker chooses: a Collection, a Set, or a tag to add or remove. */
type PickerKind = "collection" | "set" | "tag-add" | "tag-remove";

/** What the header's export opens with ticked: nothing (DEC-087). */
const NOTHING_TICKED: readonly number[] = [];

/** How long a rating or a favorite from a menu shows its tick by the title (M382); as `SavedTick`'s. */
const SAVED_SHOWN_MS = 2000;

/**
 * The rule the no-key note's Match opens on (M503): the tracks with no key checked on Beatport or
 * set by you. DEC-324: a file's own key does not take a track out of it, as it does the shown Key.
 */
const KEY_IS_EMPTY = { match: "all" as const, rules: [{ field: "key_checked", operator: "is_empty" }] };

/** A row as it reads once a rating or a favorite is set, with the tick (M382). */
function savedRow(row: LibraryTrackRow, action: BatchAction): ShownTrackRow {
  if (action.kind === "set_favorite") return { ...row, favorite: Boolean(action.value), just_saved: true };
  const stars = action.value as number | null;
  // Clearing falls back to Rekordbox's rating (DEC-057).
  return {
    ...row,
    effective_rating: stars ?? row.rating,
    rating_source: stars == null ? (row.rating == null ? null : "rekordbox") : "cuepoint",
    just_saved: true,
  };
}

const BUSY_LABEL: Record<Exclude<Busy, null>, string> = {
  importing: "Importing…",
  checking: "Comparing with Rekordbox…",
  applying: "Refreshing…",
};

export interface LibraryScreenProps {
  /**
   * Rules to open the whole library filtered by (CLEAN-12, DEC-075).
   *
   * What a Health count hands over. Applied once per navigation — its token is
   * the navigation's — so clicking the same count again opens it again, and a
   * later render does not undo whatever the user did with the bar since.
   */
  openWith?: LibraryOpening | null;
  /**
   * Start "Check for changes" once, for the navigation this token names
   * (PREP-10): the Rekordbox export's "Refresh first" from the Prepare page.
   */
  refreshWith?: string | null;
  /**
   * Open on one track, selected and in view, with Track details showing it (HDR-1): what
   * a search result sends. Applied once per navigation, over the whole library.
   */
  trackWith?: TrackOpening | null;
  /**
   * Start the import's file choice once, for the navigation this token names: File →
   * "Import a Rekordbox file…" (FLW-20) does what the Library's own button does.
   */
  importWith?: string | null;
  /** The file `importWith` reads without asking, when the guide sent one (a file dropped on it). */
  importPathWith?: string | null;
  /** Open the Export to Rekordbox dialog once, for the navigation this token names (M497). */
  exportWith?: string | null;
  /**
   * Called once a one-shot opening (`trackWith`, `importWith`, `exportWith`) has been applied, so the
   * caller can clear it from the history: Back must not reopen the file chooser or
   * re-select the track. A prop so routing stays in `App.tsx`.
   */
  onOpeningApplied?: () => void;
  /**
   * Open a track on the Clean page (CLEAN-13). A prop so routing stays in
   * `App.tsx`. Absent, the Inspector offers no link.
   */
  onOpenInClean?: (trackId: number) => void;
  /**
   * Clean's missing-file view (DEC-088), which the Rekordbox export's
   * missing-file count links to. A prop so routing stays in `App.tsx`.
   */
  onOpenMissingFiles?: () => void;
  /**
   * Clean's match window (FLW-13), where "No tracks have a Beatport key yet" and
   * the Key is empty list send the user. Called with no tracks, it opens on the
   * tracks not looked up yet; with some, on those. A prop so routing stays in `App.tsx`;
   * absent, the notes offer no button.
   */
  onOpenMatch?: (tracks?: CleanTracks) => void;
  /**
   * Open the Keys page on the playlist, Collection or Set the table is open on, or on the whole
   * library when it is open on none (PAGES-16): the Key list's "Open in Keys ›".
   */
  onOpenKeys?: (sources: Array<{ kind: "playlist" | "collection" | "set"; id: number }>) => void;
  /**
   * Open an artist's or a label's page (DISCOVER-11): from the Inspector's
   * credits, a filter chip and the operations list. A prop so routing stays in
   * `App.tsx`. Absent, none of them is offered.
   */
  onOpenEntity?: (kind: EntityKind, ref: string) => void;
  /** Open Similar tracks for one track (DISCOVER-11). Absent, not offered. */
  onOpenSimilar?: (trackId: number) => void;
  /**
   * Open a Set on the Prepare page (DEC-104): the tree's "Open in Prepare",
   * the Inspector's Sets and the Set scope's note. A prop so routing stays in
   * `App.tsx`. Absent, nothing offers it.
   */
  onOpenInPrepare?: (setId: number) => void;
}

export function LibraryScreen({
  openWith,
  refreshWith,
  trackWith,
  importWith,
  importPathWith,
  exportWith,
  onOpeningApplied,
  onOpenInClean,
  onOpenMissingFiles,
  onOpenMatch,
  onOpenKeys,
  onOpenEntity,
  onOpenSimilar,
  onOpenInPrepare,
}: LibraryScreenProps) {
  const playMarks = useTrackPlayMarks(trackIdOf);
  const { push } = useToast();
  // Read through the shared cache (C19d): a page shown again has its counts at once.
  const summaryRead = useSharedRead(LIBRARY_SUMMARY);
  const summary: LibrarySummary | null = summaryRead.value ?? null;
  const loading = summaryRead.loading;
  const [busy, setBusy] = useState<Busy>(null);
  const [diff, setDiff] = useState<RefreshDiff | null>(null);
  const [lastApplied, setLastApplied] = useState<RefreshApplied | null>(null);
  const [query, setQuery] = useState<LibraryQuery>(DEFAULT_LIBRARY_QUERY);
  const [pickerOpen, setPickerOpen] = useState(false);
  /**
   * The Rekordbox export, open, and what it opened with ticked (EXPORT-07).
   * One dialog for both ways in — the header and a Collection's menu — so
   * there is one preview and one confirm path (DEC-087).
   */
  const [exporting, setExporting] = useState<{ ids: readonly number[] } | null>(null);
  /**
   * When this session's last import finished, which is what lets the notice line
   * speak (LIB-1): it shows after an import and never while someone works in the
   * table. Kept for the session, so leaving the page and coming back keeps it.
   */
  const [importedAt, setImportedAt] = useState<number | null>(readImportedAt);
  /** Whether the ready note holds the notice line; null until it has been asked. */
  const [readyShown, setReadyShown] = useState<boolean | null>(null);
  /** Bumped by an empty Smart Collection's "Edit the rules" to open Add filter. */
  const [openAdd, setOpenAdd] = useState(0);

  const watching = useRef<{ stop: () => void }[]>([]);
  const mounted = useRef(true);
  const searchInput = useRef<HTMLInputElement>(null);
  // Ctrl+F (Cmd+F) focuses the search on this page, as on every page (C189).
  usePageSearch(searchInput);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      for (const handle of watching.current) handle.stop();
      watching.current = [];
    };
  }, []);

  useReportReadError(summaryRead.error);
  useOnReadError(summaryRead.error, (error) =>
    push(userMessage(error, "Could not read the library"), "warning"),
  );
  const loadSummary = summaryRead.refresh;
  // What is only in CuePoint, or not exported yet (M511); asked again after a refresh and an export.
  const pending = useLibraryPending([summary?.source?.imported_at, lastApplied, exporting === null]);

  // ---------------------------------------------------------------- browsing

  const playlists = usePlaylistTree();
  const collections = useCollectionTree();
  /**
   * "Save set list…" and "Copy set list" (DEC-110), shared with Prepare. Its
   * `available` is also whether this shell can do anything with a Set at all,
   * which every Set affordance on the page is offered by (PREP-09).
   */
  const setList = useSetList({
    onMessage: (message, tone) => push(message, tone),
    onGone: collections.reload,
  });
  const { vocabulary } = useFilterVocabulary();
  const facet = useFacet(query);
  const quick = useQuickFacets(query);
  const columns = useColumnLayout<LibraryTrackRow>(
    LIBRARY_TABLE_LAYOUT_KEY,
    LIBRARY_COLUMNS,
    { previousDefaultOrder: LIBRARY_PREVIOUS_DEFAULT_ORDER },
  );
  const window_ = useTrackWindow(query);
  // Stable handles: a handler that holds `window_` itself holds that render's loaded pages (E3).
  const { reload: reloadWindow, patch: patchWindow, unpatch: unpatchWindow, getRowNow } = window_;
  const selection = useTrackSelection(query, window_.total, getRowNow);
  const libraryIdentity = libraryIdentityOf(window_.identity, summary);
  const scopeTotal = useScopeTotal(query, window_.total, libraryIdentity);
  const playback = useLibraryPlayback({
    query,
    onMessage: (message) => push(message, "info"),
  });
  const [menu, setMenu] = useState<{
    x: number;
    y: number;
    rows: LibraryTrackRow[];
    index: number;
    target: BatchTarget;
    /** A row's menu is every group; the bar's is one group's entries. */
    kind: "row" | "selection";
    /** The bar's group, for a menu opened from the bar. */
    group: TrackActionGroupId | null;
    /** The first track acted on, for Explore and Review (FLW-8). */
    first: number | null;
    /** The first track's credits, for its Artist and Label pages (DISCOVER-11). */
    credits: TrackCreditLinks | null;
    /** The top of the selection bar a group's menu was opened from, so it opens above the bar (M290). */
    above?: number;
    /** Groups the bar had no room for, which its More menu holds (M72). */
    fold?: FoldedId[];
  } | null>(null);
  const [picker, setPicker] = useState<{
    kind: PickerKind;
    target: BatchTarget;
  } | null>(null);
  /** "New Set from…" open on a source, and the engine's last refusal (DEC-104). */
  const [newSetFrom, setNewSetFrom] = useState<NewSetSource | null>(null);
  const [newSetBusy, setNewSetBusy] = useState(false);
  const [newSetError, setNewSetError] = useState<string | null>(null);
  const tagsRead = useSharedRead(TAGS);
  const tags: TagUsage[] = useMemo(() => tagsRead.value?.tags ?? [], [tagsRead.value]);
  /**
   * The rules the bar is showing, which are not always the query's (ORG-12).
   *
   * While a Smart Collection is open and unchanged the table asks for it by
   * id and `query.filters` is empty, so the bar's copy is the only place the
   * rules are. `smartQuery` is what keeps the two in step.
   */
  const [barRules, setBarRules] = useState<FilterRuleSet | null>(null);
  const [smart, setSmart] = useState<SmartAttachment | null>(null);
  const [saveOpen, setSaveOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [savingError, setSavingError] = useState<string | null>(null);
  const [tagsOpen, setTagsOpen] = useState(false);
  const [tagError, setTagError] = useState<string | null>(null);
  /**
   * Collections this session's last refresh took tracks out of (DEC-011).
   *
   * The preview already had to work out which ones to warn about, so this is
   * the answer it gave, kept long enough to say something better than "drop
   * tracks onto it" to someone whose tracks have just gone.
   */
  const [emptiedByRefresh, setEmptiedByRefresh] = useState<ReadonlySet<number>>(
    () => new Set(),
  );
  /**
   * What the Beatport ids in rules an Artist or Label page sent are called
   * (DISCOVER-11), so their chips read as names. Kept while the page stays,
   * since a rule the user keeps is still that artist.
   */
  const [openedNames, setOpenedNames] = useState<Readonly<Record<string, string>>>({});

  /**
   * Open on the rules a Health count sent (CLEAN-12).
   *
   * The whole library, those rules in the bar, and nothing else: a playlist or
   * Collection left selected would narrow the count, and the number shown on
   * Health is a count of the library.
   */
  const openedWith = useRef<string | null>(null);
  useEffect(() => {
    if (!openWith || openedWith.current === openWith.token) return;
    openedWith.current = openWith.token;
    playlists.select(null);
    collections.select(null);
    setSmart(null);
    setBarRules(openWith.rules);
    setOpenedNames(openWith.names ?? {});
    setQuery({ ...DEFAULT_LIBRARY_QUERY, filters: openWith.rules });
  }, [collections, openWith, playlists]);

  /**
   * Open on a track a search found (HDR-1).
   *
   * The whole library with nothing narrowing it — a playlist, Collection, search text or
   * rule left over could hide the track — then the track selected and scrolled to, which
   * is what puts it in Track details. A track the library no longer holds selects nothing.
   */
  const openedTrack = useRef<string | null>(null);
  const [scrollTo, setScrollTo] = useState<number | null>(null);
  useEffect(() => {
    if (!trackWith || openedTrack.current === trackWith.token) return;
    openedTrack.current = trackWith.token;
    const whole: LibraryQuery = { ...DEFAULT_LIBRARY_QUERY };
    playlists.select(null);
    collections.select(null);
    setSmart(null);
    setBarRules(null);
    setOpenedNames({});
    setScrollTo(null);
    setQuery(whole);
    onOpeningApplied?.();
    void selection
      .pickTrack(trackWith.trackId, whole)
      .then((index) => {
        if (!mounted.current) return;
        if (index >= 0) setScrollTo(index);
        else push("That track is no longer in your library.", "info");
      })
      .catch(reportUnexpected);
  }, [collections, onOpeningApplied, playlists, push, selection, trackWith]);
  /** Where a row drag started, which is the only Collection position in hand. */
  const draggingRow = useRef<{ index: number; count: number } | null>(null);
  const detail = useTrackDetail(selection.selection.lastId);
  // The header's wheel lights the selected track's key (DEC-157). It is read from the
  // selected table row, which is in hand the moment the row is clicked, so the wheel
  // never waits for (or loses to a failure of) the details.
  const lastId = selection.selection.lastId;
  const selectedRow = useMemo(() => {
    if (lastId == null) return null;
    const anchored = selection.selection.anchor === null ? null : window_.source.getRow(selection.selection.anchor);
    if (anchored?.id === lastId) return anchored;
    for (let index = 0; index < window_.total; index += 1) {
      const row = window_.source.getRow(index);
      if (row?.id === lastId) return row;
    }
    return null;
  }, [lastId, selection.selection.anchor, window_.source, window_.total]);
  useReportSelectedTrack(
    lastId == null
      ? null
      : selectedRow
        ? { id: lastId, key: selectedRow.effective_key ?? null, title: selectedRow.title }
        : null,
  );

  /** True when a Key rule is on and nothing matches it (FLW-4). */
  const keyFilterFoundNothing =
    !window_.loading &&
    window_.total === 0 &&
    Boolean(barRules?.rules.some((rule) => rule.field === "key"));

  /**
   * True when the list is Health's "No Beatport key": a Key is empty rule, with
   * rows to match (FLW-14). Its note offers Match on Beatport… with these tracks.
   */
  const keyIsEmptyList =
    !window_.loading &&
    window_.total > 0 &&
    Boolean(
      barRules?.rules.some(
        // `key_checked` is Clean's "No Beatport key" count (DEC-324: a file's key does not hide a track there).
        (rule) => (rule.field === "key" || rule.field === "key_checked") && rule.operator === "is_empty",
      ),
    );

  /** The Collection the table is showing, when it is one that holds rows. */
  const scopedCollection = useMemo(() => {
    if (query.scope !== "collection" || query.collectionId == null) return null;
    const node = findCollection(collections.tree, query.collectionId);
    return node && holdsTracks(node) ? node : null;
  }, [collections.tree, query.collectionId, query.scope]);

  /**
   * The Set the table is showing, when it is one (PREP-09). The Library lists
   * each of its tracks once (fact 3), so order and removal are Prepare's: no
   * row drag and no "Remove from" here, and a note says what the rows are.
   */
  const scopedSet = scopedCollection && isSet(scopedCollection) ? scopedCollection : null;

  /**
   * The scope the header describes (R4-4). While a Smart Collection is open it
   * is that Collection even once a bar rule has changed the query (which then
   * drops the Collection id), because the header describes the scope and not
   * the rules being tried on it.
   */
  const headerScope = useMemo(
    () =>
      smart
        ? { playlistId: null, collectionId: smart.id, scope: "smart" as const }
        : { playlistId: query.playlistId, collectionId: query.collectionId, scope: query.scope },
    [query.collectionId, query.playlistId, query.scope, smart],
  );

  /**
   * What the header calls the scope: the playlist's, Collection's, Set's or
   * Smart Collection's name, the group the left pane files it under, and the
   * size the page already knows while the scope's facts are being read.
   */
  const scopeLabel = useMemo(() => {
    type Label = {
      name: string;
      group: readonly string[];
      count: number | null;
      folder: { count: number; noun: "playlist" | "Collection" } | null;
    };
    if (headerScope.collectionId != null) {
      const node = findCollection(collections.tree, headerScope.collectionId);
      const path = (id: number | null) => scopePath("Collections", flattenCollections(collections.tree), id);
      if (node) {
        return { name: node.name, group: path(node.id), count: node.track_count, folder: null } as Label;
      }
      if (smart) return { name: smart.name, group: path(null), count: null, folder: null } as Label;
    }
    if (headerScope.playlistId != null && playlists.selected?.id === headerScope.playlistId) {
      const node = playlists.selected;
      const group = scopePath("Playlists", flatten(playlists.tree), node.id);
      const folder =
        node.kind === "folder"
          ? { count: flatten(node.children).filter((child) => child.kind === "playlist").length, noun: "playlist" as const }
          : null;
      return { name: node.name, group, count: node.track_count, folder } as Label;
    }
    return { name: "All tracks", group: [], count: null, folder: null } as Label;
  }, [collections.tree, headerScope.collectionId, headerScope.playlistId, playlists.selected, playlists.tree, smart]);
  const { facts: scopeFacts } = useScopeFacts(headerScope, libraryIdentity);

  /**
   * M503: on All tracks after an import, how many tracks have no checked key (no Beatport key, none of yours), for the notice line. Zero
   * elsewhere, while the list is already filtered to them (that note is the list's own), and when
   * no track has a key (the key note says that one, DEC-201).
   */
  const keylessAfterImport =
    importedAt !== null &&
    !keyIsEmptyList &&
    (scopeFacts?.keys.length ?? 0) > 0 &&
    query.playlistId == null &&
    query.collectionId == null &&
    headerScope.playlistId == null &&
    headerScope.collectionId == null
      ? (scopeFacts?.no_key_checked ?? scopeFacts?.no_key ?? 0)
      : 0;

  /** The order the scope opens on (N4): what a third click on a sorted heading returns to. */
  const scopeDefaultSort = (): { sort: string; dir: "asc" | "desc" } => {
    if (query.collectionId != null) {
      const node = findCollection(collections.tree, query.collectionId);
      if (node) return defaultSortForCollection(node);
    }
    return { sort: defaultSortForScope(query.playlistId != null ? playlists.selected : null), dir: "asc" };
  };

  const batch = useLibraryBatch({
    onMessage: (message, tone) => push(message, tone),
    onApplied: () => {
      // The table and the pane agree about what happened without a manual
      // refresh: the rows are re-read and the tree's counts with them — and
      // the Inspector, whose values a Clean batch changes (CLEAN-13).
      reloadWindow();
      collections.reload();
      detail.reload();
    },
  });

  const clean = useLibraryClean({
    batch,
    onChanged: () => {
      reloadWindow();
      detail.reload();
    },
  });

  // M511: Save to files over the whole library, from the header's "N values not in files".
  const saveAllToFiles =
    clean.handlersFor({
      selection: { query: { playlist_id: null, collection_id: null, filters: null } },
      count: summary?.track_count ?? 0,
      trackId: null,
    }).onWriteTags ?? null;

  // A revert or a restore started from Activity changed what this page shows.
  useLibraryChanges(() => {
    reloadWindow();
    detail.reload();
  });

  /**
   * Show a track's file, or the nearest folder when it has moved (CLEAN-12's
   * reveal). A build without the folder route shows the path as it always did.
   */
  const reveal = useCallback(
    (trackId: number | null | undefined, path: string) => {
      if (trackId != null && window.cuepoint?.getTrackFolder) {
        void revealTrack(trackId).then((outcome) => {
          if (outcome) push(outcome.message, outcome.tone);
        });
        return;
      }
      void window.cuepoint?.showItemInFolder?.(path);
    },
    [push],
  );

  /**
   * Let go of the Smart Collection the bar was editing, rules and all.
   *
   * Its rules came with it and they go with it: leaving them in the bar would
   * narrow a playlist by clauses the user never typed there, and they would
   * have no way of knowing where they came from.
   */
  const leaveSmart = useCallback(() => {
    setSmart(null);
    setBarRules(null);
  }, []);

  const scopeTo = useCallback(
    (node: LibraryPlaylistNode | null) => {
      // The pane hands over a tree node and the Inspector hands over a plain
      // playlist; both are the same node, and the tree is where its children
      // live, so it is looked up rather than cast.
      const inTree = node ? findByPath(playlists.tree, node.path) : null;
      playlists.select(inTree);
      // One scope at a time in the pane. The engine would AND the two
      // (ORG-08), but a user who clicks a playlist means the playlist, and a
      // Collection still highlighted beside it would be a lie about what the
      // table is showing.
      collections.select(null);
      const dropped = smart !== null;
      // Only a Smart Collection's rules leave: the bar must keep showing any rule the query keeps.
      if (dropped) leaveSmart();
      setQuery((previous) => ({
        ...previous,
        playlistId: node?.id ?? null,
        scope: null,
        collectionId: null,
        ...(dropped ? { filters: null } : {}),
        // A set list is an order; a folder or the whole library is not
        // (DEC-044), so the scope decides what the table opens on.
        sort: defaultSortForScope(inTree),
        dir: "asc",
      }));
    },
    [collections, leaveSmart, playlists, smart],
  );

  const scopeToCollection = useCallback(
    (node: CollectionNode | null) => {
      collections.select(node);
      if (!node || node.kind === "folder") {
        // A folder is not a scope: it holds nodes, not tracks and not a
        // question. Selecting one moves the highlight and leaves the table
        // showing what it was showing.
        return;
      }
      playlists.select(null);
      const order = defaultSortForCollection(node);

      if (node.kind === "smart") {
        // Opening a Smart Collection puts its rules in the bar — visibly the
        // same clauses a user would have built by hand, because they *are* the
        // same clauses (DEC-016). The table still asks for it by id, so the
        // rules resolve on the engine's side rather than being sent twice.
        const attached: SmartAttachment = {
          id: node.id,
          name: node.name,
          saved: rulesOf(node),
        };
        setSmart(attached);
        setBarRules(attached.saved);
        setQuery((previous) => ({
          ...previous,
          playlistId: null,
          sort: order.sort,
          dir: order.dir,
          ...smartQuery(attached, attached.saved),
        }));
        return;
      }

      // A plain Collection is a scope of its own. Rules a Smart Collection
      // brought with it leave with it; rules the user built by hand stay,
      // which is the same rule `scopeTo` follows for a playlist.
      const dropped = smart !== null;
      // Only a Smart Collection's rules leave: the bar must keep showing any rule the query keeps.
      if (dropped) leaveSmart();
      setQuery((previous) => ({
        ...previous,
        playlistId: null,
        scope: "collection",
        collectionId: node.id,
        ...(dropped ? { filters: null } : {}),
        sort: order.sort,
        dir: order.dir,
      }));
    },
    [collections, leaveSmart, playlists, smart],
  );

  // The Inspector belongs to the shell (SHELL-05); the page hands its content
  // up rather than rendering into it (DEC-024).
  useInspectorSlot(
    <TrackDetailPanel
      detail={detail.detail}
      loading={detail.loading}
      error={detail.error}
      selectionCount={selection.count}
      // Overview's Add to… beside the track's Collections: the page's picker, for the track shown (D16).
      onAddToCollection={() => {
        const shown = detail.detail?.track.id;
        if (shown == null) return;
        openPicker("collection", { selection: { track_ids: [shown] }, count: 1, trackId: shown });
      }}
      // Edit values for the whole selection opens in place (K4), as the Fix ▸ menu does.
      onEditValues={
        // Offered only where editing is (a build whose engine has the override routes).
        clean.handlersFor({ selection: { track_ids: [] }, count: 0 }).onEdit
          ? () => clean.handlersFor(barTarget()).onEdit?.()
          : undefined
      }
      onSelectPlaylist={(playlist) => scopeTo(playlist)}
      // The detail read names a Collection by id, kind and name; the node with
      // its rules and its counts lives in the tree, so it is looked up rather
      // than reconstructed from three fields (ORG-10).
      onSelectCollection={(collection) =>
        scopeToCollection(findCollection(collections.tree, collection.id))
      }
      onOpenInPrepare={onOpenInPrepare ? (set) => onOpenInPrepare(set.id) : undefined}
      onError={(message) => push(message, "warning")}
      onTrackChanged={() => {
        reloadWindow();
        detail.reload();
      }}
      onOpenInClean={onOpenInClean}
      onMessage={(message) => push(message, "success")}
      onOpenEntity={onOpenEntity}
    />,
  );

  /**
   * Copy rows as text, saying what was copied.
   *
   * Takes a gatherer rather than rows because the selection's rows are fetched
   * (they can name tracks no window holds) while the menu already has its own.
   */
  const copyRows = useCallback(
    async (gather: () => Promise<LibraryTrackRow[]>, requested: number) => {
      const rows = await gather();
      const text = await gatherTracksAsText(columns.visible, rows);
      const wrote = text === "" ? false : await writeClipboard(text);
      if (!mounted.current) return;
      push(
        wrote ? copySummary(rows.length, requested) : "Could not copy to the clipboard",
        wrote ? "success" : "warning",
      );
    },
    [columns.visible, push],
  );

  const handleCopy = useCallback(
    () => copyRows(() => selection.gatherRows(), selection.count),
    [copyRows, selection],
  );

  /**
   * The credits the Explore entries need, for the first track acted on, or
   * null when no entry needs them.
   *
   * Read before the menu opens, as a selection's rows are, so the menu never
   * changes shape under the pointer. A menu that needs nothing read opens at
   * once, as it always has: only a menu of a page that can open pages waits.
   * With several tracks Explore is about the first (FLW-8).
   */
  const discoverCredits = useCallback(
    (first: number | null): Promise<TrackCreditLinks | null> | null => {
      if (!onOpenEntity || !onOpenSimilar || first == null) return null;
      return creditsFor(first, detail.detail);
    },
    [detail.detail, onOpenEntity, onOpenSimilar],
  );

  /**
   * Open the menu on a row (PLAYER-09, DEC-045).
   *
   * The target is the selection when the clicked row belongs to it, and the
   * clicked row alone otherwise — the convention every file manager follows,
   * and the one users assume when they right-click inside a selection they
   * just made.
   */
  const openMenuFor = useCallback(
    async (row: LibraryTrackRow, index: number, x: number, y: number) => {
      const inSelection = row.id != null && isSelected(selection.selection, row.id);
      // The menu opens at once (30 Oct 2026, "open now, collect on Play"): a big selection brings only
      // its first MENU_ROWS rows, enough for the menu's marks when that is all of it; Play, Play next and
      // Add to queue gather the rest when chosen (`gather` below).
      const rows =
        inSelection && selection.count > 1 ? await selection.gatherRows(Math.min(selection.count, MENU_ROWS)) : [row];
      // Playback takes rows and is capped; an organization action takes the
      // selection *as a description* and is not. The two must not be confused:
      // gathering 47,913 rows to tag them is the mistake DEC-045 exists to
      // prevent, and `rows` here is already a capped sample.
      const target: BatchTarget =
        inSelection && selection.count > 0
          ? {
              selection: batchSelection(selection.selection, query),
              count: selection.count,
              trackId: selection.count === 1 ? row.id : null,
            }
          : {
              selection: { track_ids: row.id == null ? [] : [row.id] },
              count: 1,
              trackId: row.id,
            };
      const first = rows[0]?.id ?? row.id ?? null;
      const reading = discoverCredits(first);
      const credits = reading ? await reading : null;
      setMenu({ x, y, rows, index, target, kind: "row", group: null, first, credits });
    },
    [discoverCredits, query, selection],
  );

  /** Run one organization action over a target, through ORG-07's entry point. */
  const runAction = useCallback(
    (action: BatchAction, target: BatchTarget) =>
      void batch.start({ action, selection: target.selection, count: target.count }),
    [batch],
  );

  /**
   * A rating or a favorite from the menu or the bar (M382): on screen at once, with a tick by the
   * title, and no question first however many tracks it is. The engine is told behind it; only a
   * refusal says anything, and it puts the rows back as they were.
   */
  const quickWrite = useCallback(
    (action: BatchAction, target: BatchTarget, onFailed?: () => void) => {
      const ids = target.selection.track_ids ? new Set(target.selection.track_ids) : null;
      const excluded = new Set(target.selection.exclude_track_ids ?? []);
      const patchId = patchWindow(
        (row) => row.id != null && (ids ? ids.has(row.id) : !excluded.has(row.id)),
        (row) => savedRow(row, action),
        SAVED_SHOWN_MS,
      );
      void batch.run(
        { action, selection: target.selection, count: target.count },
        {
          // Said by the tick, not a toast (M382).
          onResult: () => undefined,
          onRefused: (message) => {
            unpatchWindow(patchId);
            onFailed?.();
            push(message, "warning");
          },
        },
      );
    },
    [batch, push, patchWindow, unpatchWindow],
  );

  /**
   * Take tracks out of the open Collection at once, and offer the way back (SB2, C21).
   *
   * No question first: the toast says what happened and carries an Undo, which puts the same
   * tracks back where they were. The ids and their places are read before the removal, because
   * "everything matching" is a question that has a different answer once they are gone. Undo adds
   * them again and moves each to its old position (the engine itself only appends).
   */
  const removeFromCollection = useCallback(
    async (collection: { id: number; name: string }, target: BatchTarget) => {
      const ids =
        target.selection.track_ids ?? (await selection.gatherIds(Number.POSITIVE_INFINITY));
      const positions = await readPositions(window.cuepoint?.getCollectionEntries, collection.id, ids);
      const action: BatchAction = {
        kind: "remove_from_collection",
        value: collection.id,
        target: collection.name,
      };
      await batch.run(
        { action, selection: target.selection, count: target.count },
        {
          onResult: (result) => {
            if (result.changed === 0 || ids.length === 0) {
              push(batchSummary(action, result), "success");
              return;
            }
            // The tracks are gone from the table, so the rows that were selected are too.
            selection.clear();
            push(
              withShortfall(removedFrom(result.changed, collection.name), action, result),
              "success",
              {
                label: UNDO,
                onClick: () => {
                  void restoreTracks({
                    collectionId: collection.id,
                    trackIds: ids,
                    positions,
                    add: collections.addTracks,
                    read: window.cuepoint?.getCollectionEntries,
                    move: window.cuepoint?.reorderCollectionEntry,
                  }).then((outcome) => {
                    // The failure is told wherever the person is now; only the page's own
                    // refresh waits for the page to still be there.
                    if (outcome === "failed") push(couldNot("restore", collection.name), "error");
                    else if (outcome === "appended" && positions) {
                      push(couldNot("keep the original order of", collection.name), "warning");
                    }
                    if (outcome !== "failed" && mounted.current) reloadWindow();
                  });
                },
              },
            );
          },
        },
      );
    },
    [batch, collections, push, selection, reloadWindow],
  );

  // ------------------------------------------------- rules, saved and edited

  /**
   * The bar changed its rules.
   *
   * Everything the page has to decide about a rule set is in `smartQuery`:
   * whether the table asks a Collection by id or asks these rules directly.
   * Nothing here knows which of the three cases it is in.
   */
  const changeFilters = useCallback(
    (next: FilterRuleSet | null) => {
      setBarRules(next);
      setQuery((previous) => ({ ...previous, ...smartQuery(smart, next) }));
    },
    [smart],
  );

  /** Keep the rules and let go of the Collection they came from. */
  const detachSmart = useCallback(() => {
    setSmart(null);
    setQuery((previous) => ({ ...previous, ...smartQuery(null, barRules) }));
    collections.select(null);
  }, [barRules, collections]);

  /**
   * Write the bar's rules over the Smart Collection they came from.
   *
   * Only when asked. The whole reason the bar tracks "modified" is that a
   * saved rule set must not change because somebody narrowed a view.
   */
  const updateSmart = useCallback(async () => {
    if (!smart || !barRules) return;
    setSaving(true);
    const result = await collections.updateSmart(smart.id, barRules);
    setSaving(false);
    if (!result.ok) {
      push(result.error ?? "Could not update that Smart Collection.", "warning");
      return;
    }
    const saved: SmartAttachment = { id: smart.id, name: smart.name, saved: barRules };
    setSmart(saved);
    // Unmodified again, so the table goes back to asking the engine for the
    // Collection rather than for a copy of its rules.
    setQuery((previous) => ({ ...previous, ...smartQuery(saved, barRules) }));
    push(`Updated ${quoted(smart.name)}`, "success");
  }, [barRules, collections, push, smart]);

  /** Save the bar's rules as a new Smart Collection, and open it. */
  const saveSmart = useCallback(
    async (name: string, parentId: number | null) => {
      if (!barRules) return;
      setSaving(true);
      setSavingError(null);
      // The playlist, Collection or Set the table is open on is a scope and not
      // a rule, so it would be dropped; it is saved as "In playlist is any of"
      // (FLW-7).
      const kept = withSource(barRules, openSource(query.playlistId, scopedCollection));
      const result = await collections.saveSmart(name, kept ?? barRules, parentId);
      setSaving(false);
      if (!result.ok || !result.node) {
        setSavingError(result.error ?? "Could not save that Smart Collection.");
        return;
      }
      setSaveOpen(false);
      // Saved and opened, so what was just made is what is on screen. The node
      // the engine answered with carries the rules it stored, which is what
      // the bar now holds — not the copy that was sent.
      const node = result.node;
      const attached: SmartAttachment = {
        id: node.id,
        name: node.name,
        saved: rulesOf(node),
      };
      setSmart(attached);
      setBarRules(attached.saved);
      collections.select(node);
      playlists.select(null);
      const order = defaultSortForCollection(node);
      setQuery((previous) => ({
        ...previous,
        playlistId: null,
        sort: order.sort,
        dir: order.dir,
        ...smartQuery(attached, attached.saved),
      }));
      push(`Saved ${quoted(node.name)}`, "success");
    },
    [barRules, collections, playlists, push, query.playlistId, scopedCollection],
  );

  /** The library's tags, read again after a change. Suggestions are a convenience; a name can still be typed. */
  const loadTags = tagsRead.refresh;

  const openPicker = useCallback(
    (kind: PickerKind, target: BatchTarget) => {
      setPicker({ kind, target });
      if (kind === "tag-add" || kind === "tag-remove") void loadTags();
    },
    [loadTags],
  );

  // ------------------------------------------------------- the tag vocabulary

  /**
   * One write against the tag vocabulary, and everything it makes stale.
   *
   * A rename changes what every chip says, a merge and a delete change which
   * tracks a rule matches, and all three change the counts in the pane. The
   * table is re-read for the same reason ORG-11's batch re-reads it: what is
   * on screen has to be what the engine has.
   */
  const runTagWrite = useCallback(
    async (run: () => Promise<string>) => {
      setTagError(null);
      try {
        const said = await run();
        loadTags();
        reloadWindow();
        collections.reload();
        detail.reload();
        push(said, "success");
      } catch (error) {
        reportUnexpected(error);
        setTagError(userMessage(error, "That change did not go through."));
      }
    },
    [collections, detail, loadTags, push, reloadWindow],
  );

  /**
   * "New Set from these…" (PREP-12, DEC-063): the tracks the bar or menu acts
   * on, in the table's order, become a Set's one chapter. A Set is an order
   * and a selection is a description, so the ids are read once, here, and the
   * dialog shows how many before anything is written. Too many is refused
   * whole, before any id is read. Filed beside the Collection the table is
   * showing, as "New Set from…" files a Set beside its source.
   */
  const openNewSetFromSelection = useCallback(
    async (target: BatchTarget) => {
      const tooMany = selectionTooLarge(target.count);
      if (tooMany) {
        push(tooMany, "warning");
        return;
      }
      const inSelection = target.count > 1 || target.trackId == null;
      const ids = inSelection
        ? await selection.gatherIds(SET_ENTRY_LIMIT)
        : [target.trackId as number];
      if (!mounted.current || ids.length === 0) return;
      setNewSetError(null);
      setNewSetFrom(selectionSource(ids, scopedCollection?.parent_id ?? null));
    },
    [push, scopedCollection, selection],
  );

  const revealPath = useMemo(() => {
    const id = onlySelectedId(selection.selection, window_.total);
    if (id == null) return null;
    for (let index = 0; index < window_.total; index += 1) {
      const row = window_.source.getRow(index);
      if (row?.id === id) return row.file_path;
    }
    return detail.detail?.track.id === id ? detail.detail.track.file_path : null;
  }, [detail.detail, selection.selection, window_.source, window_.total]);

  /**
   * Hand tracks to Clean (FLW-8, FLW-12): the selection as ids, or as the
   * question and its count when "everything matching" is selected.
   */
  const openInClean = useCallback(
    async (target: BatchTarget, open: (tracks: CleanTracks) => void) => {
      const tracks = await cleanTracksFor(
        target.selection,
        target.count,
        selection.gatherIds,
        QUEUE_ACTION_LIMIT,
      );
      if (!tracks || !mounted.current) return;
      // "Everything matching" with some taken back out travels as ids; past the
      // cap it is the first of them, and the page says so rather than quietly
      // working on fewer tracks than were selected.
      if ("ids" in tracks && target.count > tracks.ids.length && !target.selection.track_ids) {
        push(cleanCapLine(tracks.ids.length, target.count), "warning");
      }
      open(tracks);
    },
    [push, selection.gatherIds],
  );

  /**
   * Everything that can be done to the tracks a menu is about, as the four
   * groups (FLW-8). The right-click menu shows them end to end and the bar
   * shows each as a button, so there is one list and they cannot drift.
   */
  const groupsFor = useCallback(
    (state: NonNullable<typeof menu>): TrackActionGroup[] => {
      const { target, rows, index, first, credits, kind } = state;
      // The rows to queue: the menu's own when it holds them all, else the selection's, gathered now.
      const queueRows = async () =>
        kind === "row" && rows.length < target.count ? selection.gatherRows(QUEUE_ACTION_LIMIT) : rows;
      const checking = clean.handlersFor(target);
      const path = kind === "row" ? (rows.length === 1 ? rows[0].file_path : null) : revealPath;
      const revealId =
        kind === "row" ? rows[0]?.id : onlySelectedId(selection.selection, window_.total);
      const marks = kind === "row" ? targetMarks(rows, target.count) : { rating: null, favorite: null };
      return trackActionGroups(
        {
          count: target.count,
          collection:
            scopedCollection && !scopedSet
              ? { id: scopedCollection.id, name: scopedCollection.name }
              : null,
          credits,
          revealable: target.count === 1 && Boolean(path),
          // The stars row starts on the rating the rows share (M299), and the favorite entry on their
          // state (M411), only when every target is in hand (targetMarks).
          rating: marks.rating,
          // Remove tag… is offered only when one of these tracks has a tag (M411): the rows' own
          // counts when every track is in hand, else the library's tags in use.
          tagCount: targetTagCount(
            rows,
            target.count,
            tagsRead.value ? tags.filter((tag) => tag.track_count > 0).length : null,
          ),
          favorite: marks.favorite,
        },
        {
          play: {
            // One row plays the view behind it (DEC-012); a selection *is* the
            // queue, because someone who picked five tracks meant those five.
            onPlay: () =>
              void (target.count === 1 && index >= 0
                ? playback.playRow(index)
                : queueRows().then((all) => playback.playRows(all))),
            onPlayNext: () => void queueRows().then((all) => playback.playNext(all)),
            onAddToQueue: () => void queueRows().then((all) => playback.addToQueue(all)),
          },
          organization: {
            onAddToCollection: () => openPicker("collection", target),
            onAddToSet: setList.available ? () => openPicker("set", target) : undefined,
            onNewSetFromSelection: setList.available
              ? () => void openNewSetFromSelection(target)
              : undefined,
            onRemoveFromCollection: () =>
              scopedCollection &&
              void removeFromCollection(
                { id: scopedCollection.id, name: scopedCollection.name },
                target,
              ),
            onAddTag: () => openPicker("tag-add", target),
            onRemoveTag: () => openPicker("tag-remove", target),
            onRate: (starsWanted) =>
              quickWrite(
                {
                  kind: "set_rating",
                  value: starsWanted,
                  target: starsWanted == null ? "no rating" : String(starsWanted),
                },
                target,
              ),
            onFavorite: (favorite) =>
              quickWrite({ kind: "set_favorite", value: favorite, target: "favorite" }, target),
          },
          // Discover's ways out of a track (DISCOVER-11): the first one acted on.
          explore:
            onOpenEntity && onOpenSimilar && first != null
              ? { onSimilar: () => onOpenSimilar(first), onOpenPage: onOpenEntity }
              : undefined,
          // Clean opens with the tracks; deciding a match is Review's (FLW-2).
          beatport: {
            onMatch: onOpenMatch
              ? () => void openInClean(target, (tracks) => onOpenMatch(tracks))
              : undefined,
            onReview: onOpenInClean && first != null ? () => onOpenInClean(first) : undefined,
            // Applying Beatport's values opens its dialog here (K4), not on Clean.
            onUseBeatport: checking.onApply,
          },
          fix: {
            // Editing opens in place (K4), drawn into More. Syncing into the files
            // is per playlist, on Clean.
            onEdit: checking.onEdit,
          },
          more: {
            // The menu's rows, not the selection's: right-clicking outside a
            // selection acts on the row under the pointer, and copy is no
            // exception. COPY_LIMIT still applies — the queue's cap is ten
            // times the clipboard's, and 50,000 rows of text is not a copy
            // anyone meant.
            onCopy: () =>
              void (kind === "row"
                ? rows.length < target.count
                  ? copyRows(() => selection.gatherRows(COPY_LIMIT), target.count)
                  : copyRows(async () => rows.slice(0, COPY_LIMIT), rows.length)
                : handleCopy()),
            onReveal: path ? () => reveal(revealId, path) : null,
          },
        },
      );
    },
    [
      clean,
      copyRows,
      handleCopy,
      onOpenEntity,
      onOpenInClean,
      onOpenMatch,
      onOpenSimilar,
      openInClean,
      openNewSetFromSelection,
      openPicker,
      playback,
      quickWrite,
      removeFromCollection,
      reveal,
      revealPath,
      scopedCollection,
      scopedSet,
      selection,
      setList.available,
      tags,
      tagsRead.value,
      window_.total,
    ],
  );

  // What the selected tracks share, for the bar's Rate and heart (E4): known only when every one is
  // in hand, as the menus read it (targetMarks); otherwise the heart favorites them all.
  const [barMarks, setBarMarks] = useState<{ rating: number | null; favorite: boolean | null }>({
    rating: null,
    favorite: null,
  });
  useEffect(() => {
    setBarMarks({ rating: null, favorite: null });
    if (selection.count <= 0 || selection.count > MENU_ROWS) return;
    let live = true;
    void selection.gatherRows(selection.count).then((rows) => {
      if (live) setBarMarks(targetMarks(rows, selection.count));
    });
    return () => {
      live = false;
    };
    // The selection itself, not the hook's fresh object each render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selection.selection, selection.count]);
  // What the bar showed before a press, so a write the engine refuses puts it back.
  const barMarksNow = useRef(barMarks);
  barMarksNow.current = barMarks;
  const rateSelection = useCallback(
    (target: BatchTarget) => (stars: number | null) => {
      const before = barMarksNow.current.rating;
      setBarMarks((marks) => ({ ...marks, rating: stars }));
      quickWrite(
        { kind: "set_rating", value: stars, target: stars == null ? "no rating" : String(stars) },
        target,
        () => setBarMarks((marks) => ({ ...marks, rating: before })),
      );
    },
    [quickWrite],
  );
  const favoriteSelection = useCallback(
    (target: BatchTarget) => (favorite: boolean) => {
      const before = barMarksNow.current.favorite;
      setBarMarks((marks) => ({ ...marks, favorite }));
      quickWrite({ kind: "set_favorite", value: favorite, target: "favorite" }, target, () =>
        setBarMarks((marks) => ({ ...marks, favorite: before })),
      );
    },
    [quickWrite],
  );

  const menuItems = useMemo((): TrackContextMenuItem[] => {
    if (!menu) return [];
    const groups = groupsFor(menu);
    // The bar opens one group; a row's menu is all of them.
    if (menu.group) {
      const own = groups.find((group) => group.id === menu.group)?.items ?? [];
      // M72: More holds the groups the bar had no room for, as submenus above its own entries.
      const folded = (menu.fold ?? []).flatMap((id): TrackContextMenuItem[] => {
        // Rate and Favorite fold first (E4): a Rate submenu, and Favorite as the one entry it is.
        if (id === "rate") {
          return [{ id: "group-rate", label: "Rate", onSelect: () => undefined, items: rateBarItems(rateSelection(menu.target), barMarks.rating) }];
        }
        if (id === "favorite") return [favoriteBarItem(barMarks.favorite, favoriteSelection(menu.target))];
        const group = groups.find((entry) => entry.id === id);
        if (!group || group.items.length === 0) return [];
        return [{ id: `group-${group.id}`, label: group.label, onSelect: () => undefined, items: group.items }];
      });
      if (folded.length === 0) return own;
      return [...folded, ...own.map((item, at) => (at === 0 ? { ...item, separatorBefore: true } : item))];
    }
    return menuFromGroups(groups);
  }, [barMarks.favorite, barMarks.rating, favoriteSelection, groupsFor, menu, rateSelection]);

  /** The tracks the bar acts on: the selection as it is now (FLW-8). */
  const barTarget = useCallback(
    (): BatchTarget => ({
      selection: batchSelection(selection.selection, query),
      count: selection.count,
      trackId: selection.count === 1 ? onlySelectedId(selection.selection, window_.total) : null,
    }),
    [query, selection.count, selection.selection, window_.total],
  );

  /** The bar's four buttons, as they stand for this selection. */
  const barGroups = groupsFor({
    x: 0,
    y: 0,
    rows: [],
    index: -1,
    target: barTarget(),
    kind: "selection",
    group: null,
    // Only whether there is a track: the menu is built when a group opens, with
    // the real first track. 0 keeps More's pages and Review from reading as absent.
    first: selection.count > 0 ? 0 : null,
    credits: null,
  });

  /**
   * Open a group of the bar under its button. What a group needs is read first,
   * as a row's menu reads its credits, so the menu never changes under the
   * pointer: the rows to queue for Play, the first track for Explore and Review.
   */
  const openGroup = useCallback(
    async (
      id: TrackActionGroupId,
      anchor: { x: number; y: number; above?: number },
      fold: FoldedId[] = [],
    ) => {
      const target = barTarget();
      // A group folded into More (M72) needs what it would need on its own button.
      const wants = (group: TrackActionGroupId) => id === group || fold.includes(group);
      const needsFirst = wants("more") || wants("beatport");
      const rows = wants("play") ? await selection.gatherRows(QUEUE_ACTION_LIMIT) : [];
      const first = needsFirst
        ? (target.trackId ?? (await selection.gatherIds(1))[0] ?? null)
        : null;
      const reading = id === "more" ? discoverCredits(first) : null;
      const credits = reading ? await reading : null;
      if (!mounted.current) return;
      setMenu({
        x: anchor.x,
        y: anchor.y,
        rows,
        // One selected track plays the view behind it, as a click on it does.
        index:
          selection.count === 1
            ? selectedRowIndex(selection.selection, window_.total, (at) => getRowNow(at)?.id)
            : -1,
        target,
        kind: "selection",
        group: id,
        first,
        credits,
        above: anchor.above,
        fold,
      });
    },
    [barTarget, discoverCredits, selection, getRowNow, window_.total],
  );

  /**
   * Tracks dropped on a Collection in the pane (ORG-09's target, ORG-11's source).
   *
   * A list of ids goes through the membership route, which answers with how
   * many were added and how many were already there. "Everything matching"
   * cannot: it is a query, and only the batch path takes one — so it goes
   * there, reports itself, and tells the pane to stay quiet rather than
   * announcing an outcome it does not have.
   */
  const dropTracks = useCallback(
    async (collectionId: number, carried: DraggedTracks) => {
      if ("ids" in carried) return collections.addTracks(collectionId, carried.ids);

      const node = findCollection(collections.tree, collectionId);
      const set = node !== null && isSet(node);
      await batch.start({
        action: {
          kind: "add_to_collection",
          value: collectionId,
          target: node?.name ?? (set ? "the Set" : "the Collection"),
          ...(set ? { holder: "set" as const } : {}),
        },
        selection: batchSelection(selection.selection, query),
        count: selection.count,
      });
      return { ok: true, silent: true };
    },
    [batch, collections, query, selection],
  );

  /**
   * A row dragged into a new place inside the Collection it belongs to.
   *
   * The position it came from is the only one the renderer knows without
   * reading the whole membership, which is why exactly one row moves and why
   * every other case is refused out loud rather than quietly.
   */
  const reorderCheck = useCallback(
    () =>
      canReorder(
        {
          scope: query.scope,
          collectionId: query.collectionId,
          sort: query.sort,
          dir: query.dir,
          q: query.q,
          filtered: Boolean(query.filters && query.filters.rules.length > 0),
        },
        scopedCollection,
      ),
    [query, scopedCollection],
  );

  /**
   * Move the Collection's entry at row `from` to the position it should end at.
   * The caller has already asked `canReorder`; with no duplicates and no filter,
   * both of which that insists on, a row's index is its position.
   */
  const moveEntry = useCallback(
    async (from: number, position: number): Promise<boolean> => {
      const read = window.cuepoint?.getCollectionEntries;
      const write = window.cuepoint?.reorderCollectionEntry;
      if (!read || !write || query.collectionId == null) return false;
      try {
        // One entry, at the position the move started from.
        const page = await read({ collectionId: query.collectionId, offset: from, limit: 1 });
        const entry = page.entries[0];
        if (!entry) return false;
        await write({ entry_id: entry.id, position });
        reloadWindow();
        collections.reload();
        return true;
      } catch (error) {
        reportUnexpected(error);
        push(userMessage(error, couldNot("move", getRowNow(from)?.title ?? undefined)), "warning");
        return false;
      }
    },
    [collections, push, query.collectionId, getRowNow, reloadWindow],
  );

  const reorderTo = useCallback(
    async (toIndex: number, transfer: DataTransfer) => {
      const allowed = reorderCheck();
      if (!allowed.ok) {
        push(allowed.why, "warning");
        return;
      }

      const carried = draggedTracks(transfer);
      const from = draggingRow.current?.index ?? null;
      if (!carried || from === null) return;
      if (!("ids" in carried) || carried.ids.length !== 1) {
        push("Tracks are rearranged one at a time.", "warning");
        return;
      }

      await moveEntry(from, movedPosition(from, toIndex));
    },
    [moveEntry, push, reorderCheck],
  );

  /**
   * Alt+↑ and Alt+↓ on the selected row (FLW-10): the keyboard's way to move a
   * Collection's track, with the drag's rules and its refusals. The selection
   * follows the track to where it landed.
   */
  const moveRowBy = useCallback(
    async (index: number, delta: -1 | 1) => {
      const allowed = reorderCheck();
      if (!allowed.ok) {
        push(allowed.why, "warning");
        return;
      }
      if (selection.count !== 1) {
        push("Tracks are rearranged one at a time.", "warning");
        return;
      }
      const target = index + delta;
      if (target < 0 || target >= window_.total) return;
      const id = onlySelectedId(selection.selection, window_.total);
      if (!(await moveEntry(index, target)) || id == null || !mounted.current) return;
      const landed = await selection.pickTrack(id, query);
      if (landed >= 0 && mounted.current) setScrollTo(landed);
    },
    [moveEntry, push, query, reorderCheck, selection, window_.total],
  );

  const saveTag = useCallback(
    (id: number, patch: TagPatch) =>
      void runTagWrite(async () => {
        const bridge = window.cuepoint?.updateTag;
        if (!bridge) throw new Error(needsDesktopApp("Editing tags"));
        const { tag } = await bridge({ id, ...patch });
        return `Saved “${tag.name}”.`;
      }),
    [runTagWrite],
  );

  const deleteTag = useCallback(
    (tag: TagUsage) =>
      void runTagWrite(async () => {
        const bridge = window.cuepoint?.deleteTag;
        if (!bridge) throw new Error(needsDesktopApp("Editing tags"));
        const { untagged } = await bridge({ id: tag.id });
        return deletedLine(tag.name, untagged);
      }),
    [runTagWrite],
  );

  const mergeTags = useCallback(
    (source: TagUsage, target: TagUsage) =>
      void runTagWrite(async () => {
        const bridge = window.cuepoint?.mergeTags;
        if (!bridge) throw new Error(needsDesktopApp("Editing tags"));
        const { moved } = await bridge({ source_id: source.id, target_id: target.id });
        return mergedLine(source.name, target.name, moved);
      }),
    [runTagWrite],
  );

  // ---------------------------------------------- what the bar is offered

  /** Every Collection a membership clause can name, folders drawn and unchoosable. */
  const filterCollections = useMemo(
    (): FilterCollectionOption[] =>
      flattenCollections(collections.tree).map((node) => ({
        id: node.id,
        name: node.name,
        depth: node.depth,
        selectable: holdsTracks(node),
        isSet: isSet(node),
      })),
    [collections.tree],
  );

  /**
   * Every place "In playlist" can name (FLW-7): the playlists and folders of
   * Rekordbox's tree, then the Collections, then the Sets, each in the order
   * its pane draws them.
   */
  const filterSources = useMemo((): FilterSourceOption[] => {
    const out: FilterSourceOption[] = [];
    const walk = (nodes: readonly PlaylistTreeNode[], depth: number) => {
      for (const node of nodes) {
        out.push({ kind: "playlist", id: node.id, name: node.name, depth });
        walk(node.children, depth + 1);
      }
    };
    walk(playlists.tree, 0);
    const own = flattenCollections(collections.tree);
    for (const node of own.filter(isCollection)) {
      out.push({ kind: "collection", id: node.id, name: node.name, depth: 0 });
    }
    for (const node of own.filter(isSet)) {
      out.push({ kind: "set", id: node.id, name: node.name, depth: 0 });
    }
    return out;
  }, [collections.tree, playlists.tree]);

  /** The folders a new Smart Collection can go in. Only folders hold nodes. */
  const folders = useMemo(
    (): FolderOption[] =>
      flattenCollections(collections.tree)
        .filter((node) => node.kind === "folder")
        .map((node) => ({ id: node.id, name: node.name, depth: node.depth })),
    [collections.tree],
  );

  /**
   * The names behind the ids a membership rule carries.
   *
   * A rule names a tag and a Collection by id so it survives a rename
   * (ORG-05); a chip has to read as the name anyway, so the page — which has
   * both vocabularies — hands the lookup to the bar.
   */
  const ruleNames = useMemo(
    (): ValueNames => ({
      tag: new Map(tags.map((tag) => [tag.id, tag.name])),
      // A Set's chip says so, as its picker entry does (PREP-09): "in Set X"
      // and "in Collection X" are one field and one rule (PREP-02).
      collection: new Map(
        flattenCollections(collections.tree).map((node) => [
          node.id,
          isSet(node) ? `${node.name} (Set)` : node.name,
        ]),
      ),
      beatport: new Map(Object.entries(openedNames)),
      rules: new Map(Object.entries(openedNames)),
      source: new Map(
        filterSources.map((source) => [
          sourceKey(source.kind, source.id),
          source.kind === "set" ? `${source.name} (Set)` : source.name,
        ]),
      ),
    }),
    [collections.tree, filterSources, openedNames, tags],
  );

  /** What the open picker offers: the tree, or the tag vocabulary. */
  const pickerItems = useMemo((): PickerItem[] => {
    if (!picker) return [];
    if (picker.kind === "collection") {
      return flattenCollections(collections.tree).map((node) => ({
        id: node.id,
        label: node.name,
        depth: node.depth,
        icon: iconForKind(node.kind),
        // A folder holds nodes and a Smart Collection holds a question
        // (DEC-061). Both are drawn and neither can be chosen, because a tree
        // with its folders taken out is a list whose indentation lies. A Set
        // holds tracks but is not a crate (fact 2): it has its own entry.
        disabled: !isCollection(node),
        hint: isCollection(node) ? formatCount(node.entry_count) : undefined,
      }));
    }
    if (picker.kind === "set") {
      // The Sets and the folders on the way to them (`setPickerNodes`).
      return setPickerNodes(collections.tree).map((node) => ({
        id: node.id,
        label: node.name,
        depth: node.depth,
        icon: iconForKind(node.kind),
        disabled: !isSet(node),
        hint: isSet(node) ? formatCount(node.entry_count) : undefined,
      }));
    }
    return tags.map((tag) => ({
      id: tag.id,
      label: tag.name,
      icon: "tag" as const,
      hint: formatCount(tag.track_count),
    }));
  }, [collections.tree, picker, tags]);

  /** Take an add to a Collection or a Set back, by the entries it made (M519). */
  const undoAdd = useCallback(
    async (entryIds: number[], name: string) => {
      const remove = window.cuepoint?.removeCollectionEntries;
      if (!remove) return;
      try {
        const { removed } = await remove({ entry_ids: entryIds });
        reloadWindow();
        collections.reload();
        push(removedFrom(removed, name), "info");
      } catch (error) {
        reportUnexpected(error);
        push(userMessage(error, couldNot("take back the add to", name)), "warning");
      }
    },
    [collections, push, reloadWindow],
  );

  const choosePicked = useCallback(
    (item: PickerItem) => {
      const current = picker;
      setPicker(null);
      if (!current) return;
      if (current.kind === "set" || current.kind === "collection") {
        // A Set takes the same operation as a Collection's (DEC-102): the engine appends to the
        // Set's last chapter and skips what it already holds (DEC-058).
        const isSetTarget = current.kind === "set";
        const action: BatchAction = {
          kind: "add_to_collection",
          value: item.id,
          target: item.label,
          ...(isSetTarget ? { holder: "set" as const } : {}),
        };
        void batch.start(
          { action, selection: current.target.selection, count: current.target.count },
          {
            // M519: the toast takes the add back, by the entries it made; a Set it cannot take back
            // offers the way to Prepare instead (a toast holds one action).
            onResult: (result) => {
              const entries = result.added_entry_ids ?? [];
              const remove = window.cuepoint?.removeCollectionEntries;
              const undo =
                remove && result.undoable !== false && entries.length > 0
                  ? {
                      label: UNDO,
                      onClick: () => void undoAdd(entries, item.label),
                    }
                  : isSetTarget && onOpenInPrepare
                    ? { label: "Open in Prepare", onClick: () => onOpenInPrepare(item.id) }
                    : undefined;
              push(batchSummary(action, result), "success", undo);
            },
          },
        );
        return;
      }
      const kind = current.kind === "tag-add" ? "add_tag" : "remove_tag";
      runAction({ kind, value: item.id, target: item.label }, current.target);
    },
    [batch, onOpenInPrepare, picker, push, runAction, undoAdd],
  );

  const createAndTag = useCallback(
    async (name: string) => {
      const current = picker;
      setPicker(null);
      const create = window.cuepoint?.createTag;
      if (!current || !create) return;
      try {
        // `create_or_get`: typing a name that already exists in another
        // capitalization reuses the tag rather than making a second one, and
        // that rule stays in the engine where the unique index enforces it.
        const { tag } = await create({ name });
        void loadTags();
        runAction({ kind: "add_tag", value: tag.id, target: tag.name }, current.target);
      } catch (error) {
        reportUnexpected(error);
        push(userMessage(error, "Could not make that tag."), "warning");
      }
    },
    [loadTags, picker, push, runAction],
  );

  // Ctrl+A selects everything the query matches. Escape lets go of it from inside the table
  // (`onClearSelection`), and Ctrl+F is `usePageSearch`'s (SHELL-10's shortcut list is the truth).
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const typing =
        event.target instanceof HTMLElement &&
        ["INPUT", "TEXTAREA", "SELECT"].includes(event.target.tagName);

      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "a" && !typing) {
        event.preventDefault();
        selection.selectAllMatching();
        return;
      }
    };
    globalThis.addEventListener("keydown", onKeyDown);
    return () => globalThis.removeEventListener("keydown", onKeyDown);
  }, [selection]);

  // ------------------------------------------------- import and refresh flow

  const run = useCallback(
    async (
      state: Exclude<Busy, null>,
      start: () => Promise<{ job_id: string }>,
    ): Promise<{ jobId: string } | null> => {
      setBusy(state);
      let jobId: string;
      try {
        jobId = (await start()).job_id;
      } catch (error) {
        reportUnexpected(error);
        if (mounted.current) setBusy(null);
        push(userMessage(error, "CuePoint could not do that"), "warning");
        return null;
      }

      const handle = followJob(jobId);
      watching.current.push(handle);
      const outcome = await handle.finished;
      watching.current = watching.current.filter((entry) => entry !== handle);
      if (!mounted.current) return null;
      setBusy(null);

      if (outcome.state !== "succeeded") {
        push(jobErrorMessage(outcome.error), "warning");
        return null;
      }
      return { jobId };
    },
    [push],
  );

  const pickFile = useCallback(async (): Promise<string | null> => {
    const open = window.cuepoint?.openXmlFileDialog;
    if (!open) {
      push(needsDesktopApp("Choosing a file"), "warning");
      return null;
    }
    const picked = await open();
    return picked.canceled ? null : picked.filePath;
  }, [push]);

  const handleImport = useCallback(async (givenPath?: string | null) => {
    const start = window.cuepoint?.startLibraryImport;
    if (!start) {
      push(NEEDS_DESKTOP, "warning");
      return;
    }
    const xmlPath = givenPath || (await pickFile());
    if (!xmlPath) return;

    setLastApplied(null);
    const done = await run("importing", () => start({ xml_path: xmlPath }));
    if (!done) return;
    loadSummary();
    // Everything downstream of the collection has to be asked again: the tree
    // was replaced row for row, and the rows behind the table are a different
    // library now. `setQuery` alone would not do it — the question after an
    // import is the same question, and the window recognizes a stale answer by
    // comparing questions.
    playlists.reload();
    setQuery({ ...DEFAULT_LIBRARY_QUERY });
    reloadWindow();
    setImportedAt(rememberImport());
    push("Rekordbox file imported", "success");
  }, [loadSummary, pickFile, playlists, push, run, reloadWindow]);

  const handleCheck = useCallback(async () => {
    const start = window.cuepoint?.startLibraryRefreshPreview;
    const results = window.cuepoint?.getJobResults;
    if (!start || !results) {
      push(NEEDS_DESKTOP, "warning");
      return;
    }

    setLastApplied(null);
    const done = await run("checking", () => start({}));
    if (!done) return;

    try {
      const payload = await results(done.jobId);
      const previewed = payload.result as RefreshDiff | undefined;
      if (!previewed) {
        push("The check finished without a result.", "warning");
        return;
      }
      // Nothing changed: no dialog to dismiss, a toast says so (R3-11).
      if (previewed.is_empty) {
        const name = fileName(previewed.xml_path ?? "");
        push(name ? `${name} has no changes` : "Your Rekordbox file has no changes", "info");
        return;
      }
      if (mounted.current) setDiff(previewed);
    } catch (error) {
      reportUnexpected(error);
      push(userMessage(error, "Could not read the preview"), "warning");
    }
  }, [push, run]);

  // Once per navigation that asked, as `openWith` is applied once.
  const refreshedWith = useRef<string | null>(null);
  useEffect(() => {
    if (!refreshWith || refreshedWith.current === refreshWith) return;
    refreshedWith.current = refreshWith;
    onOpeningApplied?.();
    void handleCheck();
  }, [handleCheck, onOpeningApplied, refreshWith]);

  // Likewise once per navigation that asked for the import's file choice.
  const importedWith = useRef<string | null>(null);
  useEffect(() => {
    if (!importWith || importedWith.current === importWith) return;
    importedWith.current = importWith;
    onOpeningApplied?.();
    void handleImport(importPathWith);
  }, [handleImport, importPathWith, importWith, onOpeningApplied]);

  const handleApply = useCallback(
    async ({ confirmReferences }: { confirmReferences: boolean }) => {
      const start = window.cuepoint?.startLibraryRefreshApply;
      const results = window.cuepoint?.getJobResults;
      if (!start || !results || !diff) return;

      // Read before the apply clears it: after this the diff is gone, and it
      // is the only thing that knows which Collections were about to lose
      // tracks (DEC-011).
      // Sets as well as Collections: PREP-02 counts them apart, so a Set a
      // refresh emptied is only known by its own list.
      const emptied = new Set([
        ...(diff.references?.collection_ids ?? []),
        ...(diff.references?.set_ids ?? []),
      ]);
      const done = await run("applying", () =>
        start({ diff_id: diff.diff_id, confirm_references: confirmReferences }),
      );
      if (mounted.current) setDiff(null);
      if (!done) return;

      let applied: RefreshApplied | null = null;
      try {
        const payload = await results(done.jobId);
        applied = (payload.result as RefreshApplied) ?? null;
        if (mounted.current) setLastApplied(applied);
      } catch {
        // The refresh succeeded; not being able to read its receipt is not a
        // failure worth reporting as one.
      }
      loadSummary();
      // A refresh deletes tracks. Rows the table is still holding may name
      // some of them, so the window is asked again even though the query has
      // not moved.
      playlists.reload();
      // M516: the search, the filters, the scope and the selection stay as they were; only what
      // they show is asked for again (a different file, below, is a different library and starts over).
      reloadWindow();
      // A refresh can delete tracks a Collection holds (DEC-011), so the
      // counts beside its name are stale the moment it lands.
      collections.reload();
      if (mounted.current) setEmptiedByRefresh(emptied);
      // A refresh can move a track to another file, whose waveform is another.
      forgetWaveforms();
      // The toast says what changed, and offers the new tracks a match (M516, M517): keys come from it.
      const fresh = applied?.new_track_ids ?? [];
      push(
        // The counts, without the library's size: the line under the title says that.
        applied ? refreshedWords(applied) : "Library refreshed.",
        "success",
        fresh.length > 0 && onOpenMatch
          ? { label: `Match the ${countNoun(fresh.length, "new track")}…`, onClick: () => onOpenMatch({ ids: fresh }) }
          : undefined,
      );
    },
    [collections, diff, loadSummary, onOpenMatch, playlists, push, run, reloadWindow],
  );

  // --------------------------------------------------------- Rekordbox export

  const openExport = useCallback(
    (ids: readonly number[]) => {
      if (!rekordboxExportBridge()) {
        push(NEEDS_DESKTOP, "warning");
        return;
      }
      setExporting({ ids });
    },
    [push],
  );

  // Once per navigation that asked for the export dialog (File → Export to Rekordbox…, M497).
  const exportedWith = useRef<string | null>(null);
  useEffect(() => {
    if (!exportWith || exportedWith.current === exportWith) return;
    exportedWith.current = exportWith;
    onOpeningApplied?.();
    openExport(NOTHING_TICKED);
  }, [exportWith, onOpeningApplied, openExport]);

  // ------------------------------------------------------------------- Sets

  /**
   * "New Set from…" a Collection, a Smart Collection or a Rekordbox playlist
   * (DEC-104): the dialog asks a name and a folder, and says what copying
   * means for this source before anything is written.
   */
  const openNewSetFrom = useCallback((node: CollectionNode | PlaylistTreeNode) => {
    setNewSetError(null);
    if ("path" in node) {
      setNewSetFrom({ kind: "playlist", id: node.id, name: node.name, parentId: null });
      return;
    }
    setNewSetFrom({
      kind: node.kind === "smart" ? "smart" : "collection",
      id: node.id,
      name: node.name,
      parentId: node.parent_id,
    });
  }, []);

  const makeSetFrom = useCallback(
    async (name: string, parentId: number | null) => {
      if (!newSetFrom) return;
      setNewSetBusy(true);
      setNewSetError(null);
      const result = await collections.createSetFrom(setSourceOf(newSetFrom), name, parentId);
      if (!mounted.current) return;
      setNewSetBusy(false);
      if (!result.ok || !result.node) {
        setNewSetError(result.error ?? "Could not make that Set.");
        return;
      }
      setNewSetFrom(null);
      // Made and opened, as a saved Smart Collection is: what was just made is
      // what the table shows, and the tree reveals it.
      scopeToCollection(result.node);
      push(newSetMadeLine(result.node.name, result.trackCount ?? 0), "success");
    },
    [collections, newSetFrom, push, scopeToCollection],
  );

  const exportDialog = (
    <RekordboxExportDialog
      open={exporting !== null}
      initialIds={exporting?.ids ?? NOTHING_TICKED}
      tree={collections.tree}
      onClose={() => setExporting(null)}
      // DEC-082: one click to the recommended path. The dialog closes and the
      // refresh starts; the export is not queued behind it, because the
      // refresh may change what the user meant to export.
      onRefreshFirst={() => {
        setExporting(null);
        void handleCheck();
      }}
      onImport={() => {
        setExporting(null);
        void handleImport();
      }}
      onOpenMissingFiles={
        onOpenMissingFiles
          ? () => {
              setExporting(null);
              onOpenMissingFiles();
            }
          : undefined
      }
    />
  );

  // ------------------------------------------------------------------ render

  const searching = query.q.trim() !== "";
  const filtering = (query.filters?.rules.length ?? 0) > 0;
  const filtered = searching || filtering;
  const empty = useMemo(
    () =>
      emptyStateFor({
        error: window_.error,
        filtered,
        searching,
        filtering,
        scope: query.scope,
        playlistId: query.playlistId,
        folder: scopeLabel.folder
          ? { name: scopeLabel.name, count: scopeLabel.folder.count, kind: "playlist" }
          : null,
        smartName: smart?.name ?? null,
        rules: (barRules?.rules ?? []).map((rule) =>
          describeRule(vocabulary, rule, ruleNames),
        ),
        emptiedByRefresh:
          query.collectionId != null && emptiedByRefresh.has(query.collectionId),
        isSet: scopedSet !== null,
      }),
    [
      barRules,
      emptiedByRefresh,
      filtered,
      filtering,
      query.collectionId,
      query.playlistId,
      query.scope,
      ruleNames,
      scopeLabel,
      scopedSet,
      searching,
      smart,
      vocabulary,
      window_.error,
    ],
  );

  /** The button an empty table offers (LIB-5): each next step is something the page already does. */
  const doEmptyAction = (id: EmptyActionId) => {
    switch (id) {
      case "clear-search":
        setQuery((previous) => ({ ...previous, q: "" }));
        break;
      case "clear-filters":
        changeFilters(null);
        break;
      case "clear-all":
        changeFilters(null);
        setQuery((previous) => ({ ...previous, q: "" }));
        break;
      case "edit-rules":
        setOpenAdd((token) => token + 1);
        break;
      case "check-rekordbox":
        void handleCheck();
        break;
      case "show-library":
        scopeTo(null);
        break;
      case "import":
        void handleImport();
        break;
      case "retry":
        window_.retry();
        break;
    }
  };

  const emptyState = <LibraryEmptyState view={empty} onAction={doEmptyAction} />;

  const selectedKeys = useMemo(() => {
    const keys = new Set<number>();
    for (let index = 0; index < window_.total; index += 1) {
      const row = window_.source.getRow(index);
      if (!row?.id) continue;
      if (selection.selection.all) {
        if (!selection.selection.excluded.has(row.id)) keys.add(row.id);
      } else if (selection.selection.ids.has(row.id)) {
        keys.add(row.id);
      }
    }
    return keys;
  }, [selection.selection, window_.source, window_.total]);

  if (loading) {
    return (
      <div className="screen screen--stack library-screen">
        {/* The header stays while the page loads, so the title does not appear late (C225). */}
        <ScreenHeader title="Library" />
        <Loading what="your library" centered />
      </div>
    );
  }

  // Nothing imported: the header's one Import button, and a plain empty state with no second one.
  // The Get started guide in the right column teaches the rest.
  if (!summary || summary.library_empty || summary.source === null) {
    return (
      <div className="screen screen--stack screen--scroll library-screen">
        <LibraryHeader
          summary={summary}
          busy={busy}
          busyLabel={busy ? BUSY_LABEL[busy] : null}
          onCheck={() => void handleCheck()}
          onImport={() => void handleImport()}
          onExport={() => openExport(NOTHING_TICKED)}
        />
        <EmptyState
          icon="library"
          headline="No library yet"
          description="Import the file Rekordbox saved, and your tracks and playlists show up here."
        />
        <RefreshPreviewDialog
          open={diff !== null}
          diff={diff}
          applying={busy === "applying"}
          onCancel={() => setDiff(null)}
          onApply={(options) => void handleApply(options)}
        />
      </div>
    );
  }

  return (
    <div className="screen library-screen library-screen--browser">
      <LibraryHeader
        summary={summary}
        scopeName={scopeLabel.name}
        scopeTrail={scopeLabel.group}
        folder={scopeLabel.folder}
        // The file is All tracks' (D14): a playlist or a Collection is not "from" it.
        showSource={headerScope.playlistId == null && headerScope.collectionId == null}
        pending={pending}
        // M103: a Set's note is one more part of the facts line, with its way to Prepare.
        scopeNote={
          scopedSet ? (
            <span className="library-screen__scope-note" role="note">
              {setScopeNote(scopedSet)}
              {onOpenInPrepare && (
                <>
                  {" "}
                  <button
                    type="button"
                    className="library-screen__scope-link cp-link cp-link--go"
                    onClick={() => onOpenInPrepare(scopedSet.id)}
                  >
                    {goTo("Prepare")}
                  </button>
                </>
              )}
            </span>
          ) : null
        }
        // M511: "N values not in files" opens Save to files on the library's tracks.
        onSaveToFiles={saveAllToFiles ?? undefined}
        onCopyPath={(path) => {
          void writeClipboard(path).then((ok) => push(ok ? "Copied the path" : "Could not copy the path", ok ? "info" : "warning"));
        }}
        facts={scopeFacts}
        fallbackCount={
          scopeLabel.count ??
          (headerScope.playlistId == null && headerScope.collectionId == null
            ? summary.track_count
            : scopeTotal)
        }
        busy={busy}
        busyLabel={busy ? BUSY_LABEL[busy] : null}
        onCheck={() => void handleCheck()}
        onImport={() => void handleImport()}
        onExport={() => openExport(NOTHING_TICKED)}
        appliedLine={lastApplied ? appliedLine(lastApplied) : null}
      />

      <div className="library-screen__body">
        <LibraryPane
          libraryTrackCount={summary.track_count}
          playlists={playlists}
          collections={collections}
          scopeIsLibrary={query.playlistId == null && query.collectionId == null}
          onSelectPlaylist={(node) => scopeTo(node)}
          onSelectCollection={(node) => scopeToCollection(node)}
          onDropTracks={dropTracks}
          onNotify={(message, tone) => push(message, tone === "warning" ? "warning" : "success")}
          onExportCollection={(node) => openExport([node.id])}
          onOpenInPrepare={onOpenInPrepare ? (node) => onOpenInPrepare(node.id) : undefined}
          onSaveSetList={setList.available ? (node) => void setList.save(node) : undefined}
          onCopySetList={setList.available ? (node) => void setList.copy(node) : undefined}
          onNewSetFrom={setList.available ? openNewSetFrom : undefined}
          canMakeSets={setList.available}
        />

        <div className="library-screen__main" data-pane="tracks">
          <div>
            {/* The notice line: one notice at a time, only after an import (LIB-1,
                DEC-201). Inside the bar's grid row, as the Set note is, so the table
                keeps the row that grows. The ready note goes first and the key note
                takes the line when it is done. */}
            {keyIsEmptyList && (
              <LibraryNoKeyNote
                count={window_.total}
                // The tracks the list shows, which are the ones without a key (M503).
                onMatch={
                  onOpenMatch
                    ? () =>
                        void openInClean(
                          {
                            selection: batchSelection(
                              { all: true, ids: new Set(), excluded: new Set(), anchor: null, lastId: null },
                              query,
                            ),
                            count: window_.total,
                            trackId: null,
                          },
                          (tracks) => onOpenMatch(tracks),
                        )
                    : undefined
                }
              />
            )}
            {/* M503: the first look after an import, on All tracks, says how many tracks have no
                key and offers to match them, in the notice slot once the ready note has gone. */}
            {keylessAfterImport > 0 && (!isReadyNoteOpen(importedAt) || readyShown === false) && (
              <LibraryNoKeyNote
                count={keylessAfterImport}
                onMatch={
                  onOpenMatch
                    ? () =>
                        void openInClean(
                          {
                            selection: batchSelection(
                              { all: true, ids: new Set(), excluded: new Set(), anchor: null, lastId: null },
                              { ...query, q: "", filters: KEY_IS_EMPTY },
                            ),
                            count: keylessAfterImport,
                            trackId: null,
                          },
                          (tracks) => onOpenMatch(tracks),
                        )
                    : undefined
                }
              />
            )}
            {!keyIsEmptyList && !keyFilterFoundNothing && isReadyNoteOpen(importedAt) && (
              <LibraryReadyNote armedAt={importedAt} onShownChange={setReadyShown} />
            )}
            {/* One key note, in either of its two roles. A Key filter that finds
                nothing in a library with no keys is the answer to a click of the
                user's own (FLW-4): it shows even if the note was dismissed, and
                takes the line from the ready note. */}
            {!keyIsEmptyList && (keyFilterFoundNothing ||
              (importedAt !== null && (!isReadyNoteOpen(importedAt) || readyShown === false))) && (
              <LibraryKeyNote
                trackCount={summary.track_count}
                asked={keyFilterFoundNothing}
              />
            )}
            <FilterBar
              searchInputRef={searchInput}
              vocabulary={vocabulary}
              // The bar's rules, not the query's: a Smart Collection that is
              // still what it saved resolves on the engine's side, so the
              // query carries an id where the bar carries the clauses.
              filters={barRules}
              onFiltersChange={changeFilters}
              query={query.q}
              onQueryChange={(q) => setQuery((previous) => ({ ...previous, q }))}
              facet={facet.facet}
              onRequestFacet={facet.load}
              collections={filterCollections}
              names={ruleNames}
              sources={filterSources}
              quickFacets={quick.facets}
              quickFacetsLoading={quick.loading}
              onRequestQuickFacets={quick.load}
              onOpenKeys={
                // Not on a Smart Collection: its rules choose the tracks, and they are no place.
                onOpenKeys && smart === null && scopedCollection?.kind !== "smart"
                  ? () => onOpenKeys(keysSources(query.playlistId, scopedCollection, barRules))
                  : undefined
              }
              onMatch={onOpenMatch ? () => onOpenMatch() : undefined}
              smart={smart}
              onSaveSmart={() => {
                setSavingError(null);
                setSaveOpen(true);
              }}
              onUpdateSmart={() => void updateSmart()}
              onDetachSmart={detachSmart}
              onManageTags={() => {
                setTagError(null);
                setTagsOpen(true);
                void loadTags();
              }}
              problem={window_.error}
              // No "Try again" in the bar: the table says it once, under "Could not load your tracks" (M119).
              onOpenPage={
                onOpenEntity ? (page) => onOpenEntity(page.kind, page.ref) : undefined
              }
              openAddToken={openAdd}
              // The plain count is the facts line's; the row says it only while a search or
              // filter narrows the view.
              count={
                scopeTotal > window_.total
                  ? {
                      long: `Showing ${formatCount(window_.total)} of ${countNoun(scopeTotal, "track")}`,
                      short: `${formatCount(window_.total)} of ${countNoun(scopeTotal, "track")}`,
                    }
                  : undefined
              }
            />
          </div>

          <div
            className="library-screen__table"
            onKeyDown={(event) => {
              // Delete takes the selection out of the open Collection, with an Undo on the
              // toast. In "All tracks", a playlist or a Set it does nothing at all: it must never
              // be a way to lose a track from the library.
              if (event.key !== "Delete" || event.defaultPrevented || event.repeat) return;
              // One removal at a time: a second press while a batch runs would remove again.
              if (batch.busy) return;
              if (event.target instanceof HTMLElement && ["INPUT", "TEXTAREA", "SELECT"].includes(event.target.tagName)) return;
              if (!scopedCollection || scopedSet || selection.count === 0) return;
              event.preventDefault();
              void removeFromCollection(
                { id: scopedCollection.id, name: scopedCollection.name },
                barTarget(),
              );
            }}
          >
            <TrackTable<LibraryTrackRow>
              columns={columns.visible}
              source={window_.source}
              widths={columns.widths}
              onWidthsChange={columns.setWidths}
              onColumnMove={columns.move}
              sort={{ key: query.sort, direction: query.dir }}
              onSortChange={(next) =>
                setQuery((previous) => ({
                  ...previous,
                  sort: next.key,
                  dir: next.direction,
                }))
              }
              // N4: a third click on the sorted heading gives the order back: the playlist's or the
              // Set's own, or the scope's default.
              onSortClear={() => setQuery((previous) => ({ ...previous, ...scopeDefaultSort() }))}
              stale={window_.stale}
              selectedKeys={selectedKeys}
              getRowKey={(row) => row.id ?? -1}
              {...playMarks}
              onColumns={() => setPickerOpen(true)}
              onSelect={selection.onRowClick}
              onClearSelection={selection.clear}
              // DEC-046's seam, finally given DEC-012's meaning: the row plays
              // and the whole view — the query, not the loaded window — becomes
              // the queue.
              onRowActivate={(_row, index) => void playback.playRow(index)}
              onRowContextMenu={(row, index, anchor) =>
                void openMenuFor(row, index, anchor.x, anchor.y)
              }
              // A row is picked up as the selection when it belongs to it, and
              // as itself otherwise — the same rule the context menu follows,
              // because they are the same gesture with a different hand.
              // The grip only where order matters: inside a Collection. Elsewhere rows
              // still drag, with nothing drawn.
              showGrip={scopedCollection != null && isCollection(scopedCollection)}
              onRowDragStart={(row, index, transfer) => {
                const inSelection = row.id != null && isSelected(selection.selection, row.id);
                if (inSelection && selection.selection.all) {
                  setDraggedQuerySelection(transfer, selection.count);
                } else if (inSelection && selection.count > 1) {
                  setDraggedTrackIds(transfer, [...selection.selection.ids]);
                } else {
                  setDraggedTrackIds(transfer, row.id == null ? [] : [row.id]);
                }
                transfer.effectAllowed = "copyMove";
                draggingRow.current = {
                  index,
                  count: inSelection ? selection.count : 1,
                };
              }}
              // Offered inside a Collection and nowhere else. Whether *this*
              // Collection can be rearranged is answered on the drop, out
              // loud, because a user dragging a row inside one has said
              // plainly what they meant.
              acceptsRowDrop={(transfer) =>
                query.scope === "collection" &&
                query.collectionId != null &&
                // A Set's rows are its tracks once each, not its entries
                // (fact 3): its order is Prepare's to change (PREP-09).
                scopedSet === null &&
                isTrackDrag(transfer)
              }
              onRowDrop={(toIndex, transfer) => void reorderTo(toIndex, transfer)}
              // Alt+↑/↓ move a row only in a plain Collection; in a Set or a
              // Smart Collection the keys do nothing, and say nothing.
              onRowMove={
                scopedCollection && !scopedSet
                  ? (index, delta) => void moveRowBy(index, delta)
                  : undefined
              }
              // Shift+F10 and the menu key open it on the last row clicked.
              activeIndex={selection.selection.anchor}
              scrollToIndex={scrollTo}
              emptyState={emptyState}
              // The shared selection bar over the table's bottom rows, drawn only while something
              // is selected (C9, C215, option 1A): over the rows, not above them, so the first
              // click of a double-click never moves the row the second lands on. Select all and
              // the count are at the end of the filter row; Columns… is the header's corner.
              bottomBar={
                selection.count > 0 ? (
                  <LibrarySelectionBar
                    groups={barGroups}
                    selected={selection.count}
                    describedByQuery={selection.selection.all}
                    openGroup={menu?.kind === "selection" ? menu.group : null}
                    onOpenGroup={(id, anchor, fold) => void openGroup(id, anchor, fold)}
                    onClear={selection.clear}
                    quick={{
                      rating: barMarks.rating,
                      favorite: barMarks.favorite,
                      onRate: rateSelection(barTarget()),
                      onFavorite: favoriteSelection(barTarget()),
                    }}
                    selectAll={
                      window_.total > 0
                        ? { total: window_.total, onSelectAll: selection.selectAllMatching }
                        : undefined
                    }
                  />
                ) : null
              }
              loading={window_.loading}
              resetKey={queryKey(query)}
              ariaLabel="Library tracks"
            />
          </div>

          {menu && (
            <TrackContextMenu
              x={menu.x}
              y={menu.y}
              // M290: a group's menu opens above the selection bar's top edge, not its button's.
              above={menu.above}
              items={menuItems}
              onClose={() => setMenu(null)}
              label={
                menu.target.count > 1
                  ? `Actions for ${formatCount(menu.target.count)} tracks`
                  : "Track actions"
              }
            />
          )}

          <PickerDialog
            open={picker !== null}
            title={
              picker?.kind === "collection"
                ? "Add to a Collection"
                : picker?.kind === "set"
                  ? "Add to a Set"
                  : picker?.kind === "tag-remove"
                    ? "Remove a tag"
                    : "Add a tag"
            }
            items={pickerItems}
            onChoose={choosePicked}
            onClose={() => setPicker(null)}
            // Only a tag can be made from here: a new Collection needs a place
            // in the tree, and this dialog has no way to ask about one.
            onCreate={picker?.kind === "tag-add" ? (name) => void createAndTag(name) : undefined}
            emptyText={
              picker?.kind === "collection"
                ? NO_COLLECTIONS
                : picker?.kind === "set"
                  ? NO_SETS
                  : "No tags yet"
            }
          />

          <BatchConfirmDialog batch={batch} />
          {clean.dialogs}
        </div>
      </div>

      <ColumnPicker
        open={pickerOpen}
        onClose={() => setPickerOpen(false)}
        columns={LIBRARY_COLUMNS}
        layout={columns.layout}
        onToggle={columns.toggle}
        onNudge={columns.nudge}
        onReset={columns.reset}
        onRestore={columns.restore}
        note="A dot marks a value you changed in CuePoint; a B marks one taken from Beatport. Rekordbox's own value is kept underneath."
      />

      <RefreshPreviewDialog
        open={diff !== null}
        diff={diff}
        applying={busy === "applying"}
        onCancel={() => setDiff(null)}
        onApply={(options) => void handleApply(options)}
      />

      {exportDialog}

      <SaveSmartDialog
        open={saveOpen}
        rules={barRules}
        vocabulary={vocabulary}
        names={ruleNames}
        folders={folders}
        // Where the tree is pointing, so the obvious folder is already chosen.
        defaultParentId={collections.selected?.parent_id ?? null}
        busy={saving}
        error={savingError}
        onSave={(name, parentId) => void saveSmart(name, parentId)}
        onClose={() => setSaveOpen(false)}
      />

      <NewSetFromDialog
        source={newSetFrom}
        folders={folders}
        busy={newSetBusy}
        error={newSetError}
        onCreate={(name, parentId) => void makeSetFrom(name, parentId)}
        onClose={() => setNewSetFrom(null)}
      />

      <TagManagerDialog
        open={tagsOpen}
        tags={tags}
        error={tagError}
        onSave={saveTag}
        onDelete={deleteTag}
        onMerge={mergeTags}
        onClose={() => setTagsOpen(false)}
      />
    </div>
  );
}
