/**
 * Everything that can be done to selected tracks, as one list (FLW-8, LIB-6).
 *
 * Four groups, Play, Organize, Beatport and More, each a list of entries. The selection bar draws every group as a button that opens its
 * entries; the right-click menu draws the same groups as submenus (Play's
 * three entries on its first lines). Both read
 * `trackActionGroups`, so the two cannot drift: an entry added here is in
 * both, and a test builds both and compares them.
 *
 * It is pure on purpose, like `trackMenu.ts` whose organization entries and
 * Rate ▸ submenu it reuses: what is offered for which selection is a thing to
 * test without opening a menu.
 */
import type { EntityKind, TrackCreditLinks } from "../../api/cuepointBridge.types";
import type { TrackContextMenuItem } from "../../components/TrackContextMenu";
import { discoverMenuItems } from "./libraryDiscover";
import {
  beatportMenuItems,
  fixMenuItems,
  type BeatportMenuHandlers,
  type FixMenuHandlers,
} from "./libraryClean";
import { organizationMenuItems, type OrganizationMenuHandlers } from "./trackMenu";
import { formatCount } from "../../format/counts";
import { starLabel } from "./trackEdits";

export type TrackActionGroupId = "play" | "organize" | "beatport" | "more";

/** The bar's two quick buttons before Play (E4): Rate, a menu, and Favorite, a heart toggle. */
export type QuickBarId = "rate" | "favorite";

/** What the bar's More can hold for want of room: a group, or one of the quick buttons. */
export type FoldedId = TrackActionGroupId | QuickBarId;

/**
 * The order the bar folds its buttons into More as it narrows: the quick buttons first, the heart
 * before Rate, then the groups from the end (E4, M72).
 */
export function barFoldOrder(
  quick: readonly QuickBarId[],
  groupIds: readonly TrackActionGroupId[],
): FoldedId[] {
  return [...[...quick].reverse(), ...groupIds.filter((id) => id !== "more").reverse()];
}

/** Rate's menu: one to five stars, then Clear rating, which falls back to Rekordbox's (DEC-057). */
export function rateBarItems(
  onRate: (stars: number | null) => void,
  /** The rating every selected track shares, marked in the menu; null when they differ or it is not known. */
  current: number | null = null,
): TrackContextMenuItem[] {
  return [
    ...[1, 2, 3, 4, 5].map((stars) => ({
      id: `rate-${stars}`,
      label: starLabel(stars),
      ...(current !== null ? { checked: current === stars } : {}),
      onSelect: () => onRate(stars),
    })),
    { id: "rate-clear", label: "Clear rating", separatorBefore: true, onSelect: () => onRate(null) },
  ];
}

/** Favorite as one entry that names what it will do: remove only when every track is a favorite. */
export function favoriteBarItem(
  favorite: boolean | null,
  onFavorite: (favorite: boolean) => void,
): TrackContextMenuItem {
  return favorite === true
    ? { id: "unfavorite", label: "Remove from favorites", onSelect: () => onFavorite(false) }
    : { id: "favorite", label: "Add to favorites", onSelect: () => onFavorite(true) };
}

/** The groups and their names, in the order the bar and the menu show them. */
export const ACTION_GROUPS: readonly { id: TrackActionGroupId; label: string }[] = [
  { id: "play", label: "Play" },
  { id: "organize", label: "Organize" },
  { id: "beatport", label: "Beatport" },
  { id: "more", label: "More" },
];

/** What the bar says on a disabled group when nothing is selected. */
const SELECT_TRACKS_FIRST = "Select tracks first";

export interface TrackActionGroup {
  id: TrackActionGroupId;
  label: string;
  items: TrackContextMenuItem[];
  /** Why the group cannot be opened, or null when it can. */
  disabledReason: string | null;
  /**
   * Entries the right-click menu lifts to its top level and the bar does not show (M299): Organize's
   * stars row and Favorite. The bar's Organize keeps seven entries or fewer (D26).
   */
  quick?: TrackContextMenuItem[];
}

export interface TrackActionContext {
  /** How many tracks the entries apply to. */
  count: number;
  /** The Collection the table is showing, when it holds rows (see `trackMenu.ts`). */
  collection: { id: number; name: string } | null;
  /** The first track's credits, for More's page entries; null while unknown. */
  credits: TrackCreditLinks | null;
  /** Whether exactly one track with a known file is acted on (Show in folder). */
  revealable: boolean;
  /** Whether all the tracks are favorites, none are, or not known (see `trackMenu.ts`). */
  favorite?: boolean | null;
  /** The rating the tracks share, for the stars row (see `trackMenu.ts`). */
  rating?: number | null;
  /** How many tags could be removed, for Remove tag… (see `trackMenu.ts`). */
  tagCount?: number | null;
}

export interface TrackActionHandlers {
  /** Absent where there is no player to talk to. */
  play?: { onPlay: () => void; onPlayNext: () => void; onAddToQueue: () => void };
  organization: OrganizationMenuHandlers;
  /** More's first entries; absent where no artist, label or Similar page can be opened. */
  explore?: {
    onSimilar: () => void;
    onOpenPage: (kind: EntityKind, ref: string) => void;
  };
  beatport?: BeatportMenuHandlers;
  /** Edit values… lives in More; saving into the files is the save bar's (C23). */
  fix?: FixMenuHandlers;
  more: {
    onCopy: () => void;
    /** Null when the file's place cannot be shown (Show in folder is disabled). */
    onReveal: (() => void) | null;
  };
}

function tracks(count: number): string {
  return `${formatCount(count)} tracks`;
}

export function playItems(
  count: number,
  handlers: NonNullable<TrackActionHandlers["play"]>,
): TrackContextMenuItem[] {
  return [
    {
      id: "play",
      // One row plays the view behind it (DEC-012); a selection *is* the
      // queue, because someone who picked five tracks meant those five.
      label: count > 1 ? `Play ${tracks(count)}` : "Play",
      onSelect: handlers.onPlay,
    },
    { id: "play-next", label: "Play next", onSelect: handlers.onPlayNext },
    { id: "add-to-queue", label: "Add to queue", onSelect: handlers.onAddToQueue },
  ];
}

/** Copy, as it is worded for this many tracks: it copies text, and says so (M412). */
function copyItem(count: number, onCopy: () => void): TrackContextMenuItem {
  return { id: "copy", label: count > 1 ? `Copy ${tracks(count)} as text` : "Copy as text", onSelect: onCopy };
}

function revealItem(
  context: TrackActionContext,
  onReveal: (() => void) | null,
): TrackContextMenuItem {
  return {
    id: "reveal",
    label: "Show in folder",
    // One track, one file: revealing five folders at once is not a thing
    // anyone asked for, so it is offered as a button that means one.
    disabled: !context.revealable || onReveal === null,
    reason:
      context.count !== 1
        ? "Select one track to show its file"
        : "This track's file is not on this computer",
    onSelect: () => onReveal?.(),
  };
}

/**
 * Copy and Show in folder, for the pages that have no Organize to hold Copy
 * (Discover's library half): they put them after their explore entries.
 */
export function moreItems(
  context: TrackActionContext,
  handlers: TrackActionHandlers["more"],
): TrackContextMenuItem[] {
  return [copyItem(context.count, handlers.onCopy), revealItem(context, handlers.onReveal)];
}

/**
 * More's list: the explore entries (Similar tracks, Artist page, Label page), a divider,
 * then the rest. The divider is the rest's first entry's `separatorBefore`, and is left off
 * when there are no explore entries above it.
 */
export function moreWithExplore(
  explore: readonly TrackContextMenuItem[],
  rest: readonly TrackContextMenuItem[],
): TrackContextMenuItem[] {
  if (explore.length === 0) return withoutLeadingDivider([...rest]);
  return [
    ...explore,
    ...rest.map((item, at) => (at === 0 ? { ...item, separatorBefore: true } : item)),
  ];
}

/** An entry that opens a divider above itself is a line along the top of a group. */
function withoutLeadingDivider(items: TrackContextMenuItem[]): TrackContextMenuItem[] {
  return items.map((item, at) => (at === 0 ? { ...item, separatorBefore: false } : item));
}

/** The four groups for these tracks. Always all four, so the bar keeps its shape. */
export function trackActionGroups(
  context: TrackActionContext,
  handlers: TrackActionHandlers,
): TrackActionGroup[] {
  const { count } = context;
  const explore =
    handlers.explore && count > 0
      ? // Page entries open the page for one track; with several, for the first.
        discoverMenuItems(
          { count: 1, credits: context.credits },
          { onSimilar: handlers.explore.onSimilar, onOpenPage: handlers.explore.onOpenPage },
        )
      : [];
  const organize = organizationMenuItems(
    {
      count,
      collection: context.collection,
      favorite: context.favorite,
      rating: context.rating,
      tagCount: context.tagCount,
    },
    handlers.organization,
  );
  const built: Record<TrackActionGroupId, TrackContextMenuItem[]> = {
    play: count > 0 && handlers.play ? playItems(count, handlers.play) : [],
    organize: organize.filter((item) => !QUICK_IDS.has(item.id)),
    beatport: beatportMenuItems({ count }, handlers.beatport ?? {}),
    more:
      count > 0
        ? moreWithExplore(explore, [
            ...fixMenuItems({ count }, handlers.fix ?? {}),
            copyItem(count, handlers.more.onCopy),
            revealItem(context, handlers.more.onReveal),
          ])
        : [],
  };

  const quick = organize.filter((item) => QUICK_IDS.has(item.id));
  return ACTION_GROUPS.map(({ id, label }) => {
    const items = withoutLeadingDivider(built[id]);
    return {
      id,
      label,
      items,
      ...(id === "organize" && quick.length > 0 ? { quick } : null),
      disabledReason:
        count <= 0 ? SELECT_TRACKS_FIRST : items.length === 0 ? "Not available here" : null,
    };
  });
}

/**
 * The bar's buttons for a page that offers only some of the four groups (Discover's
 * library half and Similar tracks): the same labels, shown by the toolbar once something
 * is selected (DEC-209); with nothing selected they carry "Select tracks first". What each opens is the
 * page's to build when it is pressed, from the same `playItems`, `moreItems` and
 * `discoverMenuItems` the Library's list is made of.
 */
export function barGroups(count: number, ids: readonly TrackActionGroupId[]): TrackActionGroup[] {
  return ACTION_GROUPS.filter(({ id }) => ids.includes(id)).map(({ id, label }) => ({
    id,
    label,
    items: [],
    disabledReason: count <= 0 ? SELECT_TRACKS_FIRST : null,
  }));
}

/** The id of the parent entry that stands for a group in the right-click menu. */
export const groupMenuId = (id: TrackActionGroupId) => `group-${id}`;

/**
 * The right-click menu: the bar's groups as submenus (FLW-8, LIB-6). Play's
 * three entries stay at the top, where a menu's first line is the thing most
 * often wanted; every other group is a parent holding exactly the entries the
 * bar's button for it opens. Groups with nothing to offer leave no gap.
 */
export function menuFromGroups(groups: readonly TrackActionGroup[]): TrackContextMenuItem[] {
  const filled = groups.filter((group) => group.items.length > 0 || (group.quick?.length ?? 0) > 0);
  const submenu = (group: TrackActionGroup): TrackContextMenuItem => ({
    id: groupMenuId(group.id),
    label: group.label,
    onSelect: () => undefined,
    items: group.items,
  });
  // The base track menu every list has is Play, then More. The Library's own groups sit between
  // them, divided and with no heading of their own (M410). Rating and Favorite are among a DJ's most
  // frequent edits, so they are lifted out of Organize to the top level (D26, M299): the stars row
  // with Favorite beside it, which the group carries apart from the bar's entries.
  const play = filled.filter((group) => group.id === "play").flatMap((group) => group.items);
  const quick: TrackContextMenuItem[] = filled.flatMap((group) => group.quick ?? []);
  const page = filled
    .filter((group) => group.id !== "play" && group.id !== "more")
    .map((group) => {
      if (group.id !== "organize") return submenu(group);
      const rest = group.items.filter((item) => {
        if (!QUICK_IDS.has(item.id)) return true;
        quick.push(item);
        return false;
      });
      return submenu({ ...group, items: rest });
    })
    .filter((entry) => entry.items === undefined || entry.items.length > 0);
  const more = filled.filter((group) => group.id === "more").map(submenu);
  const top: TrackContextMenuItem[] = [
    ...play,
    ...quick.map((item, at) => ({ ...item, separatorBefore: at === 0 })),
    ...page.map((item, at) => ({ ...item, separatorBefore: at === 0 })),
  ];
  for (const entry of more) top.push({ ...entry, separatorBefore: top.length > 0 });
  return top;
}

/** Organize's entries that the right-click menu shows at its top level, and the bar does not (M299). */
const QUICK_IDS = new Set(["rate", "favorite", "unfavorite"]);
