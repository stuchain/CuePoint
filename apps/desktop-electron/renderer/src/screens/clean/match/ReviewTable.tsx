/**
 * The review table (a review inside Playlists): every track of one playlist, as one plain table in
 * the shared table look (D8 A, `cp-data-table`).
 *
 * A **tick** column (the header tick toggles every track that has a match), **Status**
 * (Confirmed as the quiet tick and its word; To check, No match and Search failed as chips),
 * **Your track**, the **Beatport** match with the part that differs from yours marked, and a play
 * button to hear it. A ticked row shows only its tick: no tint. An unticked row dims and its match
 * is struck through. A selected row has one look: the tint and the bar.
 *
 * It selects like the Library's table (C191): a click selects only that row and opens its side
 * panel, Ctrl- or Command-click adds or removes a row, Shift-click extends from the anchor, and the
 * arrow keys move the cursor and the selection with it (Shift extends). Enter plays the track and
 * Space ticks it (C190). Double-click plays too.
 *
 * It is drawn for thousands of rows: only the rows in view exist (a fixed row height, a spacer
 * above and below), one row is in the tab order and the arrows move it. The tab owns what is
 * current and which keys move it; this draws, reports a click and says where the rows end.
 */
import { memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";

import type { ReviewTrack } from "../../../api/cuepointBridge.types";
import { Badge } from "../../../components/Badge";
import { EmptyState } from "../../../components/EmptyState";
import { Hint } from "../../../components/Hint";
import { MissingValue } from "../../../components/MissingValue";
import { PixelIcon } from "../../../components/PixelIcon";
import { PlayButton } from "../../../components/PlayButton";
import { ShowMore } from "../../../components/ShowMore";
import { useBeatportPreview } from "../../../components/preview/useBeatportPreview";
import { KeyChip } from "../../../components/wheel/KeyChip";
import { DISPUTED_HINT } from "../cleanFormat";
import { changeOf, isLowMatch, matchParts, matchPercent, statusIsQuiet, statusLabel, statusTone, type CellChange } from "./reviewList";
import type { ReviewOrder } from "./useMatchReview";

/** The row height before it has been measured (the table's own is `--row-height`), and the rows drawn beyond the ones in view. */
const ROW_HEIGHT = 26;
const OVERSCAN = 8;
/** A view not yet measured is taken to be this tall, so the first draw holds a screenful. */
const FALLBACK_VIEW = 800;

interface ReviewTableProps {
  rows: readonly ReviewTrack[];
  /** The row the cursor is on; the panel, when open, shows this one. */
  current: number | null;
  /** Bumped when a key moved the cursor with no panel open: the row takes the keyboard once it is drawn. */
  focusToken: number;
  /** Tracks the review holds that have not been read yet. */
  hasMore: boolean;
  remaining: number;
  /** Show all N: read every track that has not been read yet. */
  onShowAll: () => void;
  /** A plain click on a row: select only it and open its panel. */
  onOpen: (row: ReviewTrack) => void;
  /** Enter or a double-click on a row: play the track. */
  onPlay: (row: ReviewTrack) => void;
  /** The tracks selected: Ctrl-click, Shift-click and Ctrl+A build it. */
  selectedIds: ReadonlySet<number>;
  /** A Ctrl- or Shift-click: change the selection without opening the panel. */
  onSelect: (row: ReviewTrack, modifiers: { shift: boolean; toggle: boolean }) => void;
  /** Right-click: the page selects the row and opens the menu here. */
  onContextMenu: (row: ReviewTrack, anchor: { x: number; y: number }) => void;
  onTick: (row: ReviewTrack, ticked: boolean) => void;
  /** The header tick: tick or untick every track with a match. */
  onTickAll: (ticked: boolean) => void;
  /** A tick is being sent: the header tick waits. */
  busy: boolean;
  /** Whether every track with a match is ticked, or some, from the engine's counts for the whole review. */
  allTicked: boolean;
  someTicked: boolean;
  /** Tracks with a match: none, and the header tick has nothing to do. */
  tickable: number;
  /** How the rows are listed: the lowest match first (the default) or the run's own order. */
  order: ReviewOrder;
  /** The Match header: switch between the two orders. */
  onToggleOrder: () => void;
}

/** A Key or Genre cell: the value alone when the match agrees, otherwise "old → new" with the new in the changed tone. */
function ChangeCell({ change }: { change: CellChange }) {
  if (change.before === null && change.after === null) return <MissingValue />;
  if (!change.changed) return <>{change.before ?? change.after}</>;
  return (
    <>
      {change.before ?? "—"} → <span className="review-change__new">{change.after}</span>
    </>
  );
}

/**
 * A Key cell: the chip of the key the track had, "old → new" with the new one in the changed tone
 * when the match brings another (both as chips, so the Keys written as setting and the colours
 * apply). A key that is the person's own is shown alone: a correction beats Beatport, so
 * confirming the match does not change it.
 */
function KeyChange({ change, source }: { change: CellChange; source: "yours" | "file" | null | undefined }) {
  if (change.before === null && change.after === null) return <MissingValue />;
  if (source === "yours" && change.before !== null) {
    return <KeyChip value={change.before} source="yours" hint="Your key: the match does not change it" />;
  }
  const before = <KeyChip value={change.before} source={change.before !== null ? source : null} />;
  if (!change.changed) return before;
  return (
    <>
      {before} → <span className="review-change__new"><KeyChip value={change.after} /></span>
    </>
  );
}

function RowPreview({ row }: { row: ReviewTrack }) {
  const preview = useBeatportPreview(row.candidate ? { kind: "candidate", id: row.candidate.id } : null);
  if (!row.candidate) return null;
  const playing = preview.state === "playing";
  return (
    <PlayButton
      aria-label={playing ? `Stop the preview of ${row.title}` : `Play the Beatport preview of ${row.title}`}
      playing={playing}
      disabled={!preview.canPreview || preview.state === "none" || preview.state === "loading"}
      onClick={preview.toggle}
    />
  );
}

/** What a row reports: one object for the table's life, so a row is drawn again only when its own look changes. */
interface RowActions {
  open: (row: ReviewTrack) => void;
  play: (row: ReviewTrack) => void;
  select: (row: ReviewTrack, modifiers: { shift: boolean; toggle: boolean }) => void;
  contextMenu: (row: ReviewTrack, anchor: { x: number; y: number }) => void;
  tick: (row: ReviewTrack, ticked: boolean) => void;
}

/**
 * One track's row. Memoised: an arrow moves the cursor and the selection, which changes the look
 * of two rows; the others are the same and are not drawn again (holding Down with the panel open
 * drew every row in view again on each key).
 */
const ReviewRow = memo(function ReviewRow({
  row,
  rowIndex,
  isSelected,
  isCurrent,
  tabbable,
  actions,
}: {
  row: ReviewTrack;
  rowIndex: number;
  isSelected: boolean;
  isCurrent: boolean;
  /** The table's one tab stop. */
  tabbable: boolean;
  actions: RowActions;
}) {
  const parts = matchParts(row.candidate, row.differing);
  const off = !row.ticked;
  return (
    <tr
      data-track-id={row.track_id}
      data-status={row.status}
      aria-rowindex={rowIndex}
      className={`review-row${off ? " review-row--off" : ""}${isCurrent ? " review-row--current" : ""}`}
      aria-selected={isSelected}
      onContextMenu={(event) => {
        event.preventDefault();
        actions.contextMenu(row, { x: event.clientX, y: event.clientY });
      }}
      aria-current={isCurrent ? "true" : undefined}
      // One row is in the tab order; the arrows move it, and Ctrl+Space on it ticks it, so the
      // table is one tab stop and not a checkbox per track. Plain Space plays, as everywhere (D34).
      tabIndex={tabbable ? 0 : -1}
      // Shift-click selects a range here, never the browser's own text selection.
      onMouseDown={(event) => {
        if (event.shiftKey) event.preventDefault();
      }}
      onClick={(event) => {
        // A click on a button, a tick or a link inside the row is that control's own.
        if ((event.target as HTMLElement).closest("button, input, a")) return;
        const toggle = event.ctrlKey || event.metaKey;
        if (toggle || event.shiftKey) actions.select(row, { shift: event.shiftKey, toggle });
        else actions.open(row);
      }}
      onDoubleClick={(event) => {
        if ((event.target as HTMLElement).closest("button, input, a")) return;
        if (event.ctrlKey || event.metaKey || event.shiftKey) return;
        actions.play(row);
      }}
      onKeyDown={(event) => {
        if (event.target !== event.currentTarget || event.repeat) return;
        // Enter on the row itself plays it; on a control inside it, the control's own.
        if (event.key === "Enter") {
          event.preventDefault();
          actions.play(row);
        } else if (event.key === " " && (event.ctrlKey || event.metaKey) && !event.altKey) {
          // Ctrl+Space ticks (M465, M482); plain Space goes on to the player.
          event.preventDefault();
          if (row.tickable) actions.tick(row, !row.ticked);
        }
      }}
    >
      <td className="review-col--check">
        <Hint text={row.tickable ? undefined : "No Beatport match to sync"} portal>
          <input
            type="checkbox"
            aria-label={`Sync ${row.title} · ${row.artist}`}
            tabIndex={-1}
            checked={row.ticked}
            disabled={!row.tickable}
            onChange={(event) => actions.tick(row, event.target.checked)}
          />
        </Hint>
      </td>
      <td className="review-col--status">
        {statusIsQuiet(row.status) ? (
          <span className="cp-quiet-ok">{statusLabel(row.status)}</span>
        ) : (
          <Badge tone={statusTone(row.status)}>{statusLabel(row.status)}</Badge>
        )}
        {row.disputed && (
          <Hint text={DISPUTED_HINT} portal>
            <span className="review-row__disputed">newer match differs</span>
          </Hint>
        )}
      </td>
      <td className="review-row__yours" data-cut-hint>
        {row.title} · {row.artist}
      </td>
      <td className={`review-row__theirs${row.candidate && off ? " review-row__theirs--off" : ""}`} data-cut-hint>
        {parts.length === 0 ? (
          <MissingValue />
        ) : (
          parts.map((part, index) => (
            <span key={index} className={part.differs ? "review-part--differs" : undefined}>
              {index > 0 && " "}
              {part.text}
            </span>
          ))
        )}
      </td>
      <td className="review-col--match">
        {row.candidate ? (
          <span className={isLowMatch(row.candidate.score) ? "review-match--low" : undefined}>
            {matchPercent(row.candidate)}
          </span>
        ) : (
          <MissingValue />
        )}
      </td>
      <td className="review-col--key">
        <KeyChange change={changeOf(row.key, row.candidate?.key_camelot)} source={row.key_source} />
      </td>
      <td className="review-col--genre" data-cut-hint>
        <ChangeCell change={changeOf(row.genre, row.candidate?.genre)} />
      </td>
      <td className="review-col--preview review-row__preview">
        <RowPreview row={row} />
      </td>
    </tr>
  );
});

export function ReviewTable({
  rows,
  current,
  focusToken,
  hasMore,
  remaining,
  onShowAll,
  onOpen,
  onPlay,
  selectedIds,
  onSelect,
  onContextMenu,
  onTick,
  onTickAll,
  busy,
  allTicked,
  someTicked,
  tickable,
  order,
  onToggleOrder,
}: ReviewTableProps) {
  const tableRef = useRef<HTMLDivElement>(null);
  const headerTick = useRef<HTMLInputElement>(null);
  const [scrollTop, setScrollTop] = useState(0);
  const [viewHeight, setViewHeight] = useState(0);
  const [rowHeight, setRowHeight] = useState(ROW_HEIGHT);

  const measure = useCallback(() => {
    const node = tableRef.current;
    if (!node) return;
    setViewHeight(node.clientHeight);
    const first = node.querySelector<HTMLElement>("tbody tr[data-track-id]");
    const height = first?.getBoundingClientRect().height ?? 0;
    if (height > 0) setRowHeight(height);
  }, []);
  useLayoutEffect(() => {
    measure();
    const node = tableRef.current;
    if (!node || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    return () => observer.disconnect();
  }, [measure]);

  const high = viewHeight > 0 ? viewHeight : FALLBACK_VIEW;
  const start = Math.max(0, Math.floor(scrollTop / rowHeight) - OVERSCAN);
  const end = Math.min(rows.length, Math.ceil((scrollTop + high) / rowHeight) + OVERSCAN);
  const windowRows = useMemo(() => rows.slice(start, end), [rows, start, end]);

  // The row the cursor is on stays in view as the arrows move it.
  useEffect(() => {
    const node = tableRef.current;
    if (current === null || !node) return;
    const index = rows.findIndex((row) => row.track_id === current);
    if (index < 0) return;
    const top = index * rowHeight;
    if (top < node.scrollTop) node.scrollTop = top;
    else if (top + rowHeight > node.scrollTop + high) node.scrollTop = top + rowHeight - high;
  }, [current, high, rowHeight, rows]);

  // A key that moved the cursor moves the keyboard with it, once the row is drawn.
  const focused = useRef(focusToken);
  useEffect(() => {
    if (focused.current === focusToken || current === null) return;
    const row = tableRef.current?.querySelector<HTMLElement>(`[data-track-id="${current}"]`);
    if (row) {
      focused.current = focusToken;
      row.focus({ preventScroll: true });
    }
  });

  // Some, but not all, ticked: the header tick says so without a word.
  useEffect(() => {
    if (headerTick.current) headerTick.current.indeterminate = someTicked && !allTicked;
  }, [allTicked, someTicked]);

  // One row is in the tab order: the one the cursor is on, or, with it scrolled out of the rows
  // drawn, the first drawn, so the table can always be tabbed into.
  const wanted = current ?? rows[0]?.track_id ?? null;
  const tabStop = windowRows.some((row) => row.track_id === wanted) ? wanted : (windowRows[0]?.track_id ?? null);
  const columns = 8;

  // The callers' handlers change as the selection does; the rows are handed one object that
  // always calls the latest, so a new handler never draws every row again.
  const latest = useRef({ onOpen, onPlay, onSelect, onContextMenu, onTick });
  latest.current = { onOpen, onPlay, onSelect, onContextMenu, onTick };
  const actions = useMemo<RowActions>(
    () => ({
      open: (row) => latest.current.onOpen(row),
      play: (row) => latest.current.onPlay(row),
      select: (row, modifiers) => latest.current.onSelect(row, modifiers),
      contextMenu: (row, anchor) => latest.current.onContextMenu(row, anchor),
      tick: (row, ticked) => latest.current.onTick(row, ticked),
    }),
    [],
  );

  return (
    // The review table is its own pane for F6 (M459); the candidate panel beside it is the next.
    <div className="review__table-frame" data-pane="tracks">
      <div className="review__table" ref={tableRef} onScroll={(event) => setScrollTop(event.currentTarget.scrollTop)}>
        <table className="cp-data-table review-table" aria-rowcount={rows.length + 1}>
          <caption className="cp-visually-hidden">
            Every track of this playlist, what Beatport matched it with, and whether it will be synced
          </caption>
          <thead>
            <tr aria-rowindex={1}>
              <th scope="col" className="review-col--check">
                <input
                  ref={headerTick}
                  type="checkbox"
                  aria-label="Tick every track with a match"
                  checked={allTicked}
                  disabled={tickable === 0 || busy}
                  onChange={() => onTickAll(!allTicked)}
                />
              </th>
              <th scope="col" className="review-col--status">
                Status
              </th>
              <th scope="col">Your track</th>
              <th scope="col">
                <Hint text="Beatport match" portal>
                  <span>Beatport</span>
                </Hint>
              </th>
              <th scope="col" className="review-col--match" aria-sort={order === "score" ? "ascending" : "none"}>
                <Hint text={order === "score" ? "Lowest match first. Click for the list order" : "List order. Click for the lowest match first"} portal>
                  <button type="button" className="review-sort" onClick={onToggleOrder}>
                    Match{order === "score" && <PixelIcon name="arrow-up" className="cp-pixel-icon--text cp-pixel-icon--after" />}
                  </button>
                </Hint>
              </th>
              <th scope="col" className="review-col--key">
                Key
              </th>
              <th scope="col" className="review-col--genre">
                Genre
              </th>
              <th scope="col" className="review-col--preview">
                <span className="cp-visually-hidden">Preview</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {start > 0 && (
              <tr role="presentation" aria-hidden style={{ height: start * rowHeight }}>
                <td colSpan={columns} />
              </tr>
            )}
            {windowRows.map((row, offset) => (
              <ReviewRow
                key={row.track_id}
                row={row}
                rowIndex={start + offset + 2}
                isSelected={selectedIds.has(row.track_id)}
                isCurrent={current === row.track_id}
                tabbable={row.track_id === tabStop}
                actions={actions}
              />
            ))}
            {end < rows.length && (
              <tr role="presentation" aria-hidden style={{ height: (rows.length - end) * rowHeight }}>
                <td colSpan={columns} />
              </tr>
            )}
          </tbody>
        </table>
        {rows.length === 0 && <EmptyState compact headline="Nothing to check here" />}
        {hasMore && (
          <div className="review__more">
            <ShowMore total={rows.length + remaining} expanded={false} onToggle={onShowAll} />
          </div>
        )}
      </div>
    </div>
  );
}
