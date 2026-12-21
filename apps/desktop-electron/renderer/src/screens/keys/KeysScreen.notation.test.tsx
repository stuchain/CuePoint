import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";

import type {
  CollectionNode,
  KeySource,
  KeysPopulation,
  LibraryPlaylistNode,
  LibrarySearchResponse,
  LibraryTrackDetail,
  LibraryTrackRow,
} from "../../api/cuepointBridge.types";
import { ToastProvider } from "../../components";
import { InspectorSlotOutlet, InspectorSlotProvider } from "../../components/shell";
import { reportUnexpected } from "../../reporting/reporting";
import { ScaleProvider } from "../../tokens/ScaleContext";
import { KeysScreen } from "./KeysScreen";
import type { KeysOpening } from "./keysLink";

vi.mock("../../reporting/reporting", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../reporting/reporting")>()),
  reportUnexpected: vi.fn(() => null),
}));

const LOADED = { timeout: 3000 };

type Fn = ReturnType<typeof vi.fn>;
let bridge: Record<string, unknown>;
const mock = (name: string) => bridge[name] as Fn;

const playlist = (
  id: number,
  name: string,
  parent: number | null,
  kind: "folder" | "playlist" = "playlist",
): LibraryPlaylistNode => ({
  id,
  parent_id: parent,
  name,
  kind,
  depth: parent === null ? 0 : 1,
  position: id,
  path: parent === null ? name : `Rekordbox/${name}`,
  track_count: 10,
});

const PLAYLISTS = [
  playlist(1, "Rekordbox", null, "folder"),
  playlist(2, "Warm-up", 1),
  playlist(3, "Peak time", 1),
];

const collection = (
  id: number,
  name: string,
  kind: CollectionNode["kind"],
  parent: number | null = null,
): CollectionNode => ({
  id,
  parent_id: parent,
  kind,
  name,
  position: id,
  depth: parent === null ? 0 : 1,
  rules: null,
  sort: null,
  dir: null,
  frozen_from_id: null,
  frozen_at: null,
  entry_count: 4,
  track_count: 4,
  broken: false,
  problem: null,
  created_at: "x",
  updated_at: "x",
});

const COLLECTIONS = [
  collection(10, "Box", "collection"),
  collection(11, "Friday", "set"),
  collection(12, "Sorted", "smart"),
];

const ALL: KeysPopulation = {
  total: 1500,
  keys: [
    { code: "8A", count: 12 },
    { code: "9A", count: 3 },
    { code: "10A", count: 5 },
    { code: "11B", count: 1234 },
  ],
  no_key: 246,
};

const PICKED: KeysPopulation = {
  total: 20,
  keys: [
    { code: "1B", count: 2 },
    { code: "8A", count: 9 },
    { code: "8B", count: 4 },
  ],
  no_key: 5,
};

function track(id: number, key: string | null): LibraryTrackRow {
  return {
    id,
    rekordbox_track_id: String(id),
    title: `Track ${id}`,
    artist: `Artist ${id}`,
    remixer: null,
    album: null,
    label: "A Label",
    genre: "Techno",
    key: "12B",
    bpm: 128,
    year: 2024,
    duration_seconds: 300,
    rating: null,
    play_count: null,
    colour: null,
    date_added: null,
    comment: null,
    bitrate: null,
    file_path: `C:\\music\\${id}.mp3`,
    effective_rating: null,
    rating_source: null,
    favorite: false,
    effective_key: key,
    effective_bpm: 128,
    effective_genre: "Techno",
    effective_label: "A Label",
    effective_year: 2024,
    overridden: [],
    override_sources: {},
    match_state: "accepted",
    match_disputed: false,
    match_score: 96,
    file_status: "present",
    artwork: "none",
  };
}

const TRACKS = [track(1, "8A"), track(2, "8A"), track(3, "9A")];

function answer(params: Record<string, unknown>): LibrarySearchResponse {
  return {
    query: "",
    total: TRACKS.length,
    limit: Number(params.limit ?? 100),
    offset: Number(params.offset ?? 0),
    tracks: params.fields === "id" ? [] : TRACKS,
    track_ids: params.fields === "id" ? TRACKS.map((row) => row.id!) : undefined,
    library_empty: false,
    mode: "browse",
    scope: null,
    collection_scope: null,
    collection_id: null,
    sort: params.sort as string,
    dir: params.dir as "asc" | "desc",
    filters: (params.filters as LibrarySearchResponse["filters"]) ?? null,
  };
}

function detail(id: number): LibraryTrackDetail {
  return {
    track: TRACKS[id - 1]!,
    playlists: [],
    playlist_count: 0,
    metadata: {
      track_id: id,
      rating: null,
      rekordbox_rating: null,
      effective_rating: null,
      rating_source: null,
      favorite: false,
      notes: null,
      created_at: null,
      updated_at: null,
    },
    tags: [],
    collections: [],
  } as unknown as LibraryTrackDetail;
}

function wheelFor(code: string) {
  const number = Number(code.slice(0, -1));
  const letter = code.slice(-1);
  return {
    key: code,
    wheel: [
      { code, relation: "same" },
      { code: `${(number % 12) + 1}${letter}`, relation: "adjacent" },
      { code: `${((number + 10) % 12) + 1}${letter}`, relation: "adjacent" },
      { code: `${number}${letter === "A" ? "B" : "A"}`, relation: "relative" },
    ],
  };
}

function install(overrides: Record<string, unknown> = {}) {
  bridge = {
    getLibrarySummary: vi.fn().mockResolvedValue({ library_empty: false, track_count: 1500 }),
    getLibraryPlaylists: vi.fn().mockResolvedValue({ playlists: PLAYLISTS, total: 3 }),
    getCollections: vi.fn().mockResolvedValue({ collections: COLLECTIONS, total: 3 }),
    getKeysPopulation: vi.fn(async ({ sources }: { sources: KeySource[] }) =>
      sources.some((source) => source.kind === "all") ? ALL : PICKED,
    ),
    getCompatibleKeys: vi.fn(async ({ key }: { key: string }) => wheelFor(key)),
    browseLibrary: vi.fn(async (params: Record<string, unknown>) => answer(params)),
    getLibraryFilterFields: vi.fn().mockResolvedValue({
      fields: [],
      operators: {},
      facetable: [],
      sortable: [],
    }),
    getLibraryTrack: vi.fn(async ({ trackId }: { trackId: number }) => detail(trackId)),
    getTrackHistory: vi.fn().mockResolvedValue({ track_id: 1, changes: [], limit: 50 }),
    getTags: vi.fn().mockResolvedValue({ tags: [], categories: [] }),
    saveSmartCollection: vi.fn(async ({ name, rules }: { name: string; rules: unknown }) => ({
      collection: { ...collection(40, name, "smart"), rules },
    })),
    player: {
      playView: vi.fn().mockResolvedValue({ ok: true }),
      playQueue: vi.fn().mockResolvedValue({ ok: true }),
      playNext: vi.fn().mockResolvedValue(undefined),
      addToQueue: vi.fn().mockResolvedValue(undefined),
    },
    ...overrides,
  };
  (window as unknown as { cuepoint: unknown }).cuepoint = bridge;
}

function Where() {
  const location = useLocation();
  return (
    <p data-testid="where" data-state={JSON.stringify(location.state ?? null)}>
      {location.pathname}
    </p>
  );
}

function renderKeys(props: { openWith?: KeysOpening | null } = {}) {
  const tree = (extra: { openWith?: KeysOpening | null }) => (
    <ScaleProvider>
      <ToastProvider>
        <InspectorSlotProvider>
          <MemoryRouter initialEntries={["/keys"]}>
            <KeysScreen {...extra} />
            <Where />
          </MemoryRouter>
          <aside aria-label="Inspector">
            <InspectorSlotOutlet />
          </aside>
        </InspectorSlotProvider>
      </ToastProvider>
    </ScaleProvider>
  );
  const view = render(tree(props));
  return { ...view, again: (extra: { openWith?: KeysOpening | null }) => view.rerender(tree(extra)) };
}

const countsList = () => screen.getByRole("group", { name: "Keys in these sources" });
const rowButton = (code: string) =>
  within(countsList()).getByRole("button", { name: new RegExp(`^${code},`) });
const showWheel = () => fireEvent.click(screen.getByRole("radio", { name: "Wheel" }));
const caption = () => document.querySelector(".keys-page__caption") as HTMLElement;

async function opened() {
  const list = await screen.findByRole("group", { name: "Keys in these sources" }, LOADED);
  await within(list).findByRole("button", { name: /^8A,/ }, LOADED);
}

beforeAll(() => {
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
  Object.defineProperty(HTMLElement.prototype, "offsetWidth", { configurable: true, get: () => 1200 });
  Object.defineProperty(HTMLElement.prototype, "offsetHeight", { configurable: true, get: () => 600 });
});

afterAll(() => {
  Reflect.deleteProperty(HTMLElement.prototype, "offsetWidth");
  Reflect.deleteProperty(HTMLElement.prototype, "offsetHeight");
});

beforeEach(() => {
  vi.mocked(reportUnexpected).mockClear();
  localStorage.clear();
  // The tests below read the list unless they ask for the wheel; the first visit shows the wheel.
  localStorage.setItem("cuepoint-keys-view", "list");
  install();
});


import { resetKeyNotationForTests, saveKeyNotation } from "../../components/wheel/keyNotationSetting";

describe("F1: the Keys page's own words follow Keys written as", () => {
  afterEach(() => {
    saveKeyNotation("camelot");
    resetKeyNotationForTests();
  });

  it("the chips follow Musical, and so does the Tracks heading", async () => {
    saveKeyNotation("musical");
    renderKeys();
    await opened();
    fireEvent.click(rowButton("8A"));
    // The chip on the row is written as the setting says ("Am")...
    expect(rowButton("8A").querySelector(".key-chip")!.textContent).toContain("Am");
    // ...and the heading over the tracks says it the same way.
    await waitFor(() =>
      expect(screen.getByRole("heading", { level: 2, name: /^Tracks in / })).toBeInTheDocument(),
    );
    expect(screen.getByRole("heading", { level: 2, name: /^Tracks in / })).toHaveTextContent("Tracks in Am");
  });

  it("several keys: the caption lists the key names under Musical", async () => {
    saveKeyNotation("musical");
    renderKeys();
    await opened();
    fireEvent.click(rowButton("9A"));
    fireEvent.click(rowButton("11B"), { shiftKey: true });
    await waitFor(() => {
      const last = mock("browseLibrary").mock.calls.at(-1)![0] as { filters: any };
      expect(last.filters.rules[0].value).toEqual(["9A", "10A", "11B"]);
    });
    showWheel();
    // 9A = Em, 10A = Bm, 11B = A
    expect(caption()).toHaveTextContent(/^Em, Bm and A · /);
  });
});
