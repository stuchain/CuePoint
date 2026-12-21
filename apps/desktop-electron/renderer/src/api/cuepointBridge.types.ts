/**
 * A job's progress, as the engine's `progress_to_dict` sends it. Every job type
 * reports through this one shape; most fill only the counts and the message.
 */
export interface ProgressInfo {
  completed_tracks: number;
  total_tracks: number;
  matched_count: number;
  unmatched_count: number;
  current_track: { title: string; artists: string };
  elapsed_time: number;
  eta_seconds: number | null;
  status_message: string | null;
  reliability_state: string | null;
  percentage: number;
}

/** Health of the bundled audio player (PLAYER-03). */
export interface PlayerStatus {
  available: boolean;
  running: boolean;
  reconnecting: boolean;
  restartAttempts: number;
  error?: string;
  source?: string;
}

/** What is playing, as mirrored from mpv. */
export interface PlaybackState {
  filePath: string | null;
  playing: boolean;
  paused: boolean;
  positionSeconds: number | null;
  durationSeconds: number | null;
  volume: number;
  muted: boolean;
}

export type RepeatMode = "off" | "one" | "all";

export type QueueItemStatus = "pending" | "playing" | "failed";

/** One entry in the playback queue (PLAYER-04). */
export interface QueueItem {
  id: string;
  trackId: number | null;
  filePath: string;
  title: string;
  artist: string;
  /** What the player bar and the queue panel show for a DJ (PLAYER-06). */
  key: string | null;
  bpm: number | null;
  /** The record label and the year, when the track brings them: the facts line is artist, label, key, BPM, year. */
  label?: string | null;
  year?: number | null;
  durationSeconds: number | null;
  status: QueueItemStatus;
  /** Why it could not be played, in plain words, while `status` is "failed" (BAR-9). */
  failure?: string;
}

/**
 * The shape of the queue, pushed on every change (PLAYER-08).
 *
 * Not its contents: at PLAYER-05's 50,000-track cap those are about 14.5 MB,
 * and this is pushed several times a second while a track plays. The panel
 * reads what it can see through `queueWindow`.
 */
export interface QueueSnapshot {
  length: number;
  currentId: string | null;
  currentIndex: number;
  /** The playing entry, so the bar needs no window request. */
  currentItem: QueueItem | null;
  shuffle: boolean;
  repeat: RepeatMode;
}

/** One page of the queue, in play order (PLAYER-08). */
export interface QueueWindow {
  offset: number;
  total: number;
  items: QueueItem[];
}

/** What a caller adds to the queue; ids and status are assigned in main. */
export interface QueueItemInput {
  trackId?: number | null;
  filePath: string;
  title?: string;
  artist?: string;
  key?: string | null;
  bpm?: number | null;
  label?: string | null;
  year?: number | null;
  durationSeconds?: number | null;
}

/** One loudness reading in dB, -120 (silence) to 0 (full scale). */
export interface PlayerLevels {
  rmsDb: number;
  peakDb: number;
  /** Playback position in seconds when the reading was taken, or null. */
  position: number | null;
}

export interface PlayerSnapshot {
  status: PlayerStatus;
  playback: PlaybackState;
  queue: QueueSnapshot;
  /** The output settings and what they actually resolved to (PLAYER-11). */
  audio: AudioState;
}

export type PlayerPlayResult =
  | { ok: true }
  | { ok: false; code: string; error: string };

/**
 * The result of queueing a whole view (PLAYER-05).
 *
 * `truncated` and `message` exist because a view can be larger than a queue is
 * allowed to be, and doing less than was asked without saying so is the one
 * outcome that is not acceptable.
 */
export type PlayerPlayViewResult =
  | {
      ok: true;
      queued: number;
      total: number;
      truncated: boolean;
      message: string | null;
    }
  | { ok: false; code: string; error: string };

/**
 * The player bridge (PLAYER-03, extended by PLAYER-04).
 *
 * Everything that plays goes through the queue, which is why there is no
 * single-file `play`: one path means the queue and what is actually playing
 * cannot disagree.
 */
/** Mirrors `MediaKeyState` in `electron/mediaKeys.ts`. */
export type MediaKeyStatus = "held" | "unavailable" | "taken" | "idle";

/**
 * Something the player wants said once (PLAYER-10, DEC-054).
 *
 * `track-failed` covers files that would not play — one message per run of
 * failures, however many tracks it covers. `player-unavailable` is mpv itself
 * being gone, which is a different problem with a different answer.
 *
 * Mirrors `PlayerNoticeKind` in `electron/playbackFailures.ts`.
 */
export type PlayerNoticeKind =
  | "track-failed"
  | "player-unavailable"
  | "audio-fallback"
  | "media-keys-unavailable";

export interface PlayerNotice {
  /** Rises with every notice, so a repeat can be told from a re-delivery. */
  id: number;
  kind: PlayerNoticeKind;
  message: string;
  /** How many tracks it covers; zero when it is not about tracks. */
  count: number;
  /** True when playback stopped as a result. */
  stopped: boolean;
}

/**
 * The audio output as chosen and as it actually is (PLAYER-11, DEC-055).
 *
 * The two come apart when a fallback happens — exclusive output refused by a
 * busy device, a chosen interface unplugged — and the settings panel shows
 * both, because a toggle that says "on" while the audio is shared is a lie.
 */
export interface AudioSettings {
  device: string;
  exclusive: boolean;
}

export interface AudioState extends AudioSettings {
  activeDevice: string;
  activeExclusive: boolean;
  /** False on Linux, where there is no exclusive mode to offer. */
  exclusiveSupported: boolean;
}

export interface AudioDevice {
  name: string;
  description: string;
}

export interface AudioDevicesResult {
  ok: boolean;
  devices: AudioDevice[];
  error?: string;
  code?: string;
}

export interface PlayerBridge {
  getState: () => Promise<PlayerSnapshot>;
  /**
   * Whether the machine's media keys are driving CuePoint.
   *
   * `"unavailable"` is macOS refusing them until Accessibility is granted;
   * `"taken"` is another application owning them, which is not a problem.
   */
  mediaKeyStatus?: () => Promise<MediaKeyStatus>;
  /** Play a view's worth of tracks, starting at one of them (DEC-012). */
  playQueue: (items: QueueItemInput[], startIndex?: number) => Promise<PlayerPlayResult>;
  /**
   * Play the whole of the view described by `params` (PLAYER-05).
   *
   * Send the query, not the rows: the table holds a window, and the queue is
   * the whole view in the view's own order.
   */
  playView: (
    params: LibraryBrowseParams,
    startIndex?: number,
  ) => Promise<PlayerPlayViewResult>;
  /** One page of the queue, in play order (PLAYER-08). */
  queueWindow: (offset: number, limit: number) => Promise<QueueWindow>;
  /** DEC-013's two append actions. */
  playNext: (items: QueueItemInput[]) => Promise<void>;
  addToQueue: (items: QueueItemInput[]) => Promise<void>;
  next: () => Promise<void>;
  previous: () => Promise<void>;
  jumpTo: (index: number) => Promise<void>;
  removeFromQueue: (id: string) => Promise<void>;
  moveInQueue: (from: number, to: number) => Promise<void>;
  clearQueue: () => Promise<void>;
  setShuffle: (on: boolean) => Promise<void>;
  setRepeat: (mode: RepeatMode) => Promise<void>;
  pause: () => Promise<void>;
  resume: () => Promise<void>;
  toggle: () => Promise<void>;
  stop: () => Promise<void>;
  seek: (seconds: number) => Promise<void>;
  setVolume: (volume: number) => Promise<void>;
  setMuted: (muted: boolean) => Promise<void>;
  /** The output devices mpv can see right now (PLAYER-11, DEC-055). */
  audioDevices: () => Promise<AudioDevicesResult>;
  setAudioSettings: (settings: Partial<AudioSettings>) => Promise<PlayerPlayResult>;
  /** Subscribe to state pushes; returns an unsubscribe function. */
  subscribeState: (onState: (snapshot: PlayerSnapshot) => void) => () => void;
  /**
   * Subscribe to live loudness readings (at most 30 a second); returns an unsubscribe
   * function. Where the meter could not be added to the player, no readings arrive, and the
   * bridge does not say so: availability is not exposed here, so a consumer treats "no readings
   * for more than a second while playing" as unavailable.
   */
  subscribeLevels: (onLevels: (reading: PlayerLevels) => void) => () => void;
  /**
   * Subscribe to one-off notices (PLAYER-10): a track that would not play, or
   * a player that is gone. Not replayed on subscribe — a notice is an event,
   * and a reloaded window must not show a toast about something it missed.
   *
   * One exception, delivered once to the first subscriber:
   * `media-keys-unavailable` is decided at startup, before any renderer exists,
   * and describes a permission that is still missing when the window opens.
   * Query `mediaKeyStatus` for it instead of relying on catching the notice.
   */
  subscribeNotices: (onNotice: (notice: PlayerNotice) => void) => () => void;
}

export interface EngineStatus {
  connected: boolean;
  version?: string;
  sessionId?: string;
  error?: string;
  /** True while a bounded auto-restart is in progress (DEC-028). */
  reconnecting?: boolean;
  restartAttempts?: number;
  /**
   * True while the engine has been started but has not answered yet.
   *
   * Distinct from `connected: false` on its own, which means the engine is not
   * there: this one resolves by waiting. A packaged macOS engine needs about
   * ten seconds on a cold start.
   */
  starting?: boolean;
}

export type JobState = "queued" | "running" | "succeeded" | "failed" | "cancelled";

/** One job's status, from `getJob` and from its event stream. */
export interface JobStatus {
  id: string;
  /**
   * On a stream's frame, the frame's kind (`status`, or `error` when the stream itself
   * failed or timed out), not the job's: the job's kind is on `EngineJobSummary.type`.
   */
  type?: string;
  state: JobState;
  progress?: Partial<ProgressInfo>;
  error?: { code: string; message: string };
  demo?: boolean;
}

export interface JobResultsResponse {
  id: string;
  state: JobState;
  /**
   * What a job produced when its answer is not a list of matched tracks — a
   * refresh preview's diff, or what an apply did. Served here rather than on
   * the status payload, which is polled for every job.
   */
  result?: RefreshDiff | RefreshApplied | TagWritePreview | TagWriteResult | TagRestoreResult | RekordboxExportResult | DiscoveryRunResult | BeatportPlaylistResult | BeatportResolveResult | Record<string, unknown>;
}

/** The file type the save dialog filters on; Clean's export names Excel `xlsx` here. */
export type ExportFormat = "csv" | "json" | "xlsx";

/** What the page tells main about the app theme (M492). */
export interface WindowThemeChoice {
  /** `--bg-app`, as `#rgb` or `#rrggbb`. */
  background: string;
  scheme: "dark" | "light";
}

/** What the Log viewer asks the native save dialog to write (M264): text, never a path. */
export interface LogTextSaveRequest {
  text: string;
  /** A few words for the file name, made safe by main. */
  label?: string | null;
}

/** The dialog's answer: the file written, or that none was chosen. */
export type LogTextSaveResult = { canceled: true } | { canceled: false; filePath: string };

export type OpenXmlDialogResult =
  | { canceled: true }
  | { canceled: false; filePath: string };

export interface SupportBundleExportResult {
  canceled: boolean;
  bundle_path?: string;
  file_name?: string;
  size_bytes?: number;
}

export interface LogsDirResponse {
  logs_dir: string;
}

export interface CuepointLogResponse {
  logs_dir: string;
  cuepoint_log: string;
  size_bytes: number;
}

export interface ClearOkResponse {
  ok: boolean;
}

/** Which build this is, as Electron main reports it (REPORT-07). */
export interface AppBuildInfo {
  /** The app's version, the same as the engine's. */
  version: string;
  /** `cuepoint@<version>`: the release name every report carries. */
  release: string;
  /** The short commit the build was made from, or null for a build that recorded none. */
  dist: string | null;
  environment: "production" | "development";
}

export interface MenuSizeState {
  /** The sizes View → Size offers, in order, each with its words (`scaleChoices`). Every size is allowed (R3), so none is sent greyed. */
  options: ReadonlyArray<{ value: number; label: string }>;
  /** The size in use now, one of `options`. */
  current: number;
}

/**
 * Whether error reports may be sent (REPORT-01, DEC-128). Stored by Electron
 * main, which tells the engine; on from the first launch.
 */
export interface ErrorReportingState {
  enabled: boolean;
  /**
   * Whether Electron main has set error reporting up (REPORT-06): with no
   * address to send to, the page's reporter does not start. Absent from an
   * older main, which reads as not set up.
   */
  configured?: boolean;
}

export interface PrivacyExitPrefs {
  clearCacheOnExit: boolean;
  clearLogsOnExit: boolean;
}

export type SaveExportDialogResult =
  | { canceled: true }
  | { canceled: false; filePath: string };

export interface BeatportTokenStatus {
  configured: boolean;
  masked: string | null;
  /**
   * Where the token in force comes from: the environment, the desktop sign-in (held in the
   * engine's memory) or the config key. Additive: an older engine sends none.
   */
  source?: "env" | "session" | "config" | null;
}

/**
 * The Beatport sign-in, as main reports it (C12). A state and a masked preview, never the token:
 * the token lives in main and the engine's memory, and no bridge method returns it.
 */
export interface BeatportAuth {
  state: "signed_out" | "signed_in" | "expired" | "pasted" | "env" | "unavailable";
  /** "••••abcd", or null when there is no token to show (signed out, or the environment's). */
  masked: string | null;
  /** When the sign-in ends, as an ISO date-time; null when it has no known end. */
  expires_at: string | null;
  /** Whether the token is encrypted at rest. False means a sign-in lasts until the app quits. */
  secure_storage: boolean;
}

export interface BeatportTokenTestResult {
  ok: boolean;
  message: string;
  /** Why a failed test failed: Beatport said no, or it could not be asked. */
  reason?: "missing" | "rejected" | "unreachable";
}

/** C14: the candidate a library row proposes, as the Match table compares it. */
export interface MatchProposal {
  candidate_id: number;
  key: string | null;
  bpm: number | null;
  genre: string | null;
  /** M95: the first genre `genre` names ("Indie Dance, House, Indie Dance|Dark Disco" → "Indie Dance"). */
  genre_primary?: string | null;
  label: string | null;
  year: number | null;
  mix: string | null;
  score: number | null;
  guard_ok: boolean;
}

/**
 * Library search (DEC-023, SHELL-04).
 *
 * Mirrors the engine's `/api/v1/library/search` response. That shape is a
 * public contract — Phase 4's Library UI extends the same endpoint rather than
 * introducing another search path — so these types are kept in step with
 * `library_api.py` and `engineClient.ts` deliberately, not incidentally.
 */
export interface LibraryTrackRow {
  id: number | null;
  rekordbox_track_id: string;
  title: string;
  artist: string;
  remixer: string | null;
  album: string | null;
  label: string | null;
  genre: string | null;
  key: string | null;
  bpm: number | null;
  year: number | null;
  duration_seconds: number | null;
  /** Stars, 0-5. The parser converts Rekordbox's 0/51/…/255 at import. */
  rating: number | null;
  play_count: number | null;
  colour: string | null;
  date_added: string | null;
  comment: string | null;
  bitrate: number | null;
  file_path: string;
  /**
   * CuePoint's own layer, resolved (ORG-08, DEC-057). `rating` above stays
   * exactly what Rekordbox imported; this is what to draw, and
   * `rating_source` says which of the two it came from. Notes are not here on
   * purpose — the Inspector reads one track and can afford them.
   */
  effective_rating: number | null;
  rating_source: "cuepoint" | "rekordbox" | null;
  favorite: boolean;
  /**
   * The five fields CuePoint can override, as a user sees them (CLEAN-05,
   * DEC-068): the override when there is one, otherwise the plain field above,
   * which stays what Rekordbox imported. `overridden` names the fields an
   * override supplies. Optional only because fixtures written before CLEAN-05
   * describe valid rows; the engine always sends them.
   */
  effective_key?: string | null;
  /**
   * Whose key `effective_key` is (PAGES-15, DEC-201): `yours` for a correction,
   * `beatport` for the accepted match's, `file` for the file's own key when neither is
   * known (DEC-324; shown with a "?"), null when the track has none. `key_name` is its
   * name ("A minor"). `key` above stays Rekordbox's imported value.
   */
  key_source?: "yours" | "beatport" | "file" | null;
  key_name?: string | null;
  /** FLW-5: what a search matched this row on besides its words; null for its words. */
  matched_on?: "key" | "bpm" | null;
  effective_bpm?: number | null;
  effective_genre?: string | null;
  /**
   * M95: the genres `effective_genre` names, split on commas and pipes, each once,
   * and the first of them. The raw string above is kept; a table shows
   * `genre_primary`, a hint lists `genres`.
   */
  genres?: string[];
  genre_primary?: string | null;
  effective_label?: string | null;
  effective_year?: number | null;
  overridden?: Array<"key" | "bpm" | "genre" | "label" | "year">;
  /**
   * Where each override came from (CLEAN-13): applied from a Beatport match, or
   * typed by a person — the latest history row for it. Only overridden fields
   * are named.
   */
  override_sources?: Partial<Record<"key" | "bpm" | "genre" | "label" | "year", OverrideSource>>;
  /**
   * Where the track stands with Clean (CLEAN-11), each read through its filter's
   * own expression, so a row marked "needs review" is a row that filter finds.
   * Null when the engine did not read them for this row. Optional for
   * CLEAN-05's reason: fixtures written before this step describe valid rows.
   */
  match_state?: MatchState | null;
  match_disputed?: boolean | null;
  /** The score of the candidate the state points at (CLEAN-13). */
  match_score?: number | null;
  /** C14: the candidate a waiting or accepted match points at; null when none. */
  match_proposal?: MatchProposal | null;
  file_status?: FileStatus | null;
  artwork?: ArtworkState | null;
  /**
   * M411: how many tags the track has, on a browse or search row, so "Remove tag…" is offered only
   * to tracks that have one. Null when the engine could not read it; absent on other rows.
   */
  tag_count?: number | null;
}

/** Where an override came from (CLEAN-05): applied from Beatport, or typed. */
export type OverrideSource = "beatport" | "cuepoint";

export interface LibrarySearchResponse {
  query: string;
  total: number;
  limit: number;
  offset: number;
  tracks: LibraryTrackRow[];
  /** True when nothing has been imported yet — a different problem from "no
   *  matches", and one the UI has to answer differently. */
  library_empty: boolean;
  /**
   * What the engine was asked, echoed back (LIBUI-03) so a late response can
   * be recognized by what it answers rather than by bookkeeping the renderer
   * keeps in step. Optional because the fixtures written against SHELL-04's
   * shape describe valid requests; the engine always sends these.
   */
  mode?: "search" | "browse";
  scope?: number | null;
  sort?: string;
  dir?: "asc" | "desc";
  /**
   * The rule set the response was computed for, echoed like the rest — a
   * filter changes neither scope, sort nor text, so without it two requests
   * produce responses nothing can tell apart (LIBUI-05).
   */
  filters?: FilterRuleSet | null;
  /**
   * What actually ran, a Smart Collection's saved clauses included (ORG-13).
   *
   * Separate from `filters`, which echoes the request: inside a Smart
   * Collection the request carries no clauses at all — the scope carries the
   * question (DEC-061) — and a staleness check comparing the two has to be
   * comparing the same thing.
   */
  filters_applied?: FilterRuleSet | null;
  /** CuePoint's own scope, echoed back beside Rekordbox's (ORG-08). */
  collection_scope?: "collection" | "smart" | null;
  collection_id?: number | null;
  /** Present only when ids were asked for; `tracks` is then empty. */
  track_ids?: number[];
}

/**
 * The library filter model (DEC-043, DEC-016).
 *
 * The same structure Phase 6 saves as a Smart Collection. Flat and AND-only
 * for v1, with `match` on the wire from the start so adding "any" later
 * changes no shape. The renderer never invents a field or an operator: both
 * come from `getLibraryFilterFields()`.
 */
export interface FilterRule {
  field: string;
  operator: string;
  value?: unknown;
}

export interface FilterRuleSet {
  match: "all";
  rules: FilterRule[];
}

export interface LibraryBrowseParams {
  q?: string;
  playlistId?: number | null;
  sort?: string;
  dir?: "asc" | "desc";
  filters?: FilterRuleSet | null;
  limit?: number;
  offset?: number;
  /** Ask for ids instead of rows — a selection crossing unloaded rows. */
  fields?: "id";
  /**
   * CuePoint's own scope (ORG-08). A Collection opens in the order the user
   * arranged unless `sort` says otherwise; a Smart Collection resolves to the
   * rules it saved and is narrowed further by anything in `filters`.
   */
  scope?: "collection" | "smart";
  collectionId?: number | null;
}

/** One node of the mirrored Rekordbox tree; read-only source data (DEC-031). */
export interface LibraryPlaylistNode {
  id: number;
  parent_id: number | null;
  name: string;
  kind: "folder" | "playlist";
  depth: number;
  position: number;
  /** Derived and not guaranteed unique — a name may contain the separator. */
  path: string;
  track_count: number;
}

export interface LibraryPlaylistTree {
  playlists: LibraryPlaylistNode[];
  total: number;
}

/** One key on the Camelot wheel and how it relates to the asked key (PAGES-10). */
export interface CompatibleKey {
  code: string;
  relation: "same" | "adjacent" | "relative";
}

/** What mixes with a key: the key in Camelot, and the wheel's lit keys. */
export interface CompatibleKeys {
  key: string;
  wheel: CompatibleKey[];
}

/** One source the Keys page counts: the whole library, a playlist, a Collection or a Set (PAGES-16). */
export interface KeySource {
  kind: "all" | "playlist" | "collection" | "set";
  /** Absent for the whole library. */
  id?: number;
}

/** One Camelot key and how many tracks in the sources hold it. */
export interface KeyPopulationEntry {
  code: string;
  count: number;
  /** DEC-324: how many of `count` show the file's own key, not checked on Beatport yet. */
  file?: number;
}

/** The keys of chosen sources in Camelot order; a track in several sources counts once. */
export interface KeysPopulation {
  total: number;
  keys: KeyPopulationEntry[];
  /** Tracks with no key at all (DEC-324: a file's key counts as one). */
  no_key: number;
  /** DEC-324: how many tracks show only the file's key. */
  file_total?: number;
}

export interface LibraryFacetValue {
  /** Null is the "no value" bucket, which the `is_empty` operator filters by. */
  value: string | null;
  count: number;
  /**
   * What to show, when that is not the value itself. A tag's value is its id,
   * because that is what a rule carries and what survives a rename; its label
   * is the tag's name. Absent for every field that is its own label.
   */
  label?: string;
}

export interface LibraryFacetRange {
  field: string;
  min: number | null;
  max: number | null;
  missing: number;
}

export interface LibraryFacet {
  field: string;
  values: LibraryFacetValue[];
  /** True when the field has more values than were returned. */
  truncated: boolean;
  total_values: number;
  /** Present for number fields only. */
  range: LibraryFacetRange | null;
}

/** What the Key, BPM and Genre quick filters offer for one view (FLW-4). */
export interface LibraryQuickFacets {
  /** The view's keys in Camelot order (1A, 1B, 2A ... 12B), with counts. */
  keys: Array<{ value: string; count: number }>;
  /** Tracks in the view with no key at all (DEC-324: a file's key counts as one). */
  no_key: number;
  /** DEC-324: tracks in the view with no key checked on Beatport or set by you (`no_key` plus the file-only ones). */
  no_key_checked?: number;
  bpm: { min: number | null; max: number | null; missing: number };
  genres: Array<{ value: string; count: number }>;
  genres_total: number;
  genres_truncated: boolean;
  /** Tracks in the view, every rule applied. */
  total: number;
  /** The view's total length in whole seconds; a track with no length adds nothing. */
  total_seconds: number;
  /** Tracks in the view with no length. */
  duration_missing: number;
}

export interface LibraryFilterField {
  name: string;
  /**
   * All nine kinds, each with a control in the bar since ORG-12. `name`
   * (DISCOVER-03) is an artist or a label compared by identity: typed as text,
   * and the engine folds case, accents and punctuation before it compares.
   * `beatport` (DISCOVER-07) is an artist or a label by its Beatport id, the
   * rule an Artist or Label page hands the Library once resolution knows it.
   */
  type: "text" | "number" | "date" | "bool" | "tag" | "collection" | "name" | "beatport" | "source";
  label: string;
  /**
   * The group the Field list shows this under (LIB-7), sent by the engine so
   * the bar keeps no copy of the grouping. Optional because vocabularies
   * recorded before it describe valid fields; the engine always sends it.
   * `source` (FLW-7) is "In playlist": a list of `{kind, id}` playlists,
   * Collections and Sets.
   */
  group?: string;
  facetable: boolean;
  integer: boolean;
  /**
   * What the number means, when a plain number is not the whole of it.
   * `"stars"` is a rating on the five-star scale, so the bar offers five stars
   * rather than a box to type `4` into — for every field the engine says is
   * one, which is how all three rating layers get the same control without the
   * renderer holding a list of their names (DEC-043). Null is a plain value,
   * and so is a unit this build does not recognize.
   */
  unit: string | null;
  operators: string[];
  /**
   * The fixed values a text field holds, each with its name (CLEAN-13), or null
   * for a field whose values are the library's own. A field with choices is
   * offered as a choice rather than a text box, and a chip reads the name.
   * Optional because vocabularies recorded before CLEAN-13 describe valid
   * fields; the engine always sends it.
   */
  choices?: LibraryFilterChoice[] | null;
}

export interface LibraryFilterChoice {
  value: string;
  label: string;
}

/** How many values an operator takes, as the engine describes it. */
export interface LibraryFilterOperator {
  arity: "none" | "single" | "pair" | "list";
}

export interface LibraryFilterVocabulary {
  fields: LibraryFilterField[];
  /**
   * Every operator any field allows, and its arity. The renderer builds one
   * control for "between" and another for "is empty" from this rather than
   * from a table of its own, so it cannot offer a clause the engine refuses.
   */
  operators: Record<string, LibraryFilterOperator>;
  facetable: string[];
  sortable: string[];
}

/** Rekordbox's kinds of mark, from its `Type` 0–4 (WAVE-04). */
export type TrackCueKind = "cue" | "fade_in" | "fade_out" | "load" | "loop";

/** One cue point, loop, fade or load point, read-only from Rekordbox (DEC-118). */
export interface TrackCue {
  kind: TrackCueKind;
  /** The hot cue slot, 0–7 for A–H; null for a memory cue. */
  hot_cue: number | null;
  start_ms: number;
  /** Where a loop ends; null for anything else. */
  end_ms: number | null;
  name: string | null;
  /** `#rrggbb`, or null when Rekordbox gave no colour. */
  color: string | null;
}

/** A track's beat grid, summed up; the markers travel with its waveform. */
export interface TrackBeatGridSummary {
  markers: number;
  /** The first marker's tempo. */
  bpm: number;
  min_bpm: number;
  max_bpm: number;
  /** True when the grid changes tempo, not merely when it has several markers. */
  variable: boolean;
}

/** A track's cue points and beat grid, as the track detail carries them (WAVE-04). */
export interface TrackMarksSummary {
  /**
   * Whether the library's marks have been read. False on a library imported
   * before WAVE-04 whose source has changed since: its marks arrive with the
   * next refresh, which is not the same as having none.
   */
  read: boolean;
  hot_cues: number;
  memory_cues: number;
  cues: TrackCue[];
  beat_grid: TrackBeatGridSummary | null;
}

/** A track and where it sits in the collection — the Inspector (DEC-047). */
export interface LibraryTrackDetail {
  track: LibraryTrackRow;
  playlists: LibraryPlaylistNode[];
  playlist_count: number;
  /** CuePoint's own layer, notes included (ORG-08, DEC-057). */
  metadata: TrackMetadata;
  tags: Array<Pick<Tag, "id" | "name" | "category" | "colour">>;
  collections: Array<Pick<CollectionNode, "id" | "name" | "kind">>;
  /**
   * Its artists and label as links to their pages (DISCOVER-11). Absent
   * from an engine older than the pages, which the Inspector draws as text.
   */
  credits?: TrackCreditLinks;
  /**
   * Its cue points and beat grid, read-only from Rekordbox (WAVE-04). Absent
   * from an engine older than them, which the Inspector shows as nothing.
   */
  marks?: TrackMarksSummary;
}

/**
 * CuePoint's own organization (ORG-08).
 *
 * Mirrors `organization_api.py`'s explicit field lists, and `engineClient.ts`'s
 * copy of them. Two declarations of one shape, one in each process, because
 * neither can import the other's — the desktop contract test compares them.
 */
export type CollectionKind = "folder" | "collection" | "smart" | "set";

export interface CollectionNode {
  id: number;
  parent_id: number | null;
  kind: CollectionKind;
  name: string;
  position: number;
  depth: number;
  /** A Smart Collection's saved rules; null for anything else (DEC-061). */
  rules: FilterRuleSet | null;
  sort: string | null;
  dir: "asc" | "desc" | null;
  frozen_from_id: number | null;
  frozen_at: string | null;
  /** Rows held, duplicates counted — DEC-058 lets the two counts differ. */
  entry_count: number;
  track_count: number;
  /** A Smart Collection whose saved rules cannot be run right now (ORG-06). */
  broken: boolean;
  problem: string | null;
  created_at: string;
  updated_at: string;
}

export interface CollectionTree {
  collections: CollectionNode[];
  total: number;
}

/** One track's place in one Collection. Removal addresses `id` (DEC-058). */
export interface CollectionEntry {
  id: number;
  collection_id: number;
  track_id: number;
  position: number;
  added_at: string;
}

export interface CollectionEntryPage {
  collection_id: number;
  entries: CollectionEntry[];
  entry_count: number;
  track_count: number;
  offset: number;
}

/** What a subtree delete would take, or did — ORG-09's confirmation. */
export interface CollectionSubtree {
  folders: number;
  collections: number;
  smart_collections: number;
  /** Sets that would go (PREP-02); `nodes` counts them. */
  sets: number;
  entries: number;
  nodes: number;
}

export interface CollectionAdded {
  added: number;
  skipped: number;
  added_track_ids: number[];
  skipped_track_ids: number[];
  /** M519: the entries those tracks became; removing them is the undo of the add. */
  added_entry_ids: number[];
}

export interface FrozenCollection {
  collection: CollectionNode;
  source_id: number;
  source_name: string;
  track_count: number;
}

export interface Tag {
  id: number;
  name: string;
  category: string | null;
  colour: string | null;
  created_at: string;
}

export interface TagUsage extends Tag {
  track_count: number;
}

export interface TagVocabulary {
  tags: TagUsage[];
  categories: string[];
}

/** CuePoint's layer for one track, notes included (DEC-057). */
export interface TrackMetadata {
  track_id: number;
  /** The override, or null. Different from zero, which is a rating. */
  rating: number | null;
  rekordbox_rating: number | null;
  effective_rating: number | null;
  rating_source: "cuepoint" | "rekordbox" | null;
  favorite: boolean;
  notes: string | null;
  created_at: string | null;
  updated_at: string | null;
}

/** One row of a track's field history (DEC-008). */
export interface TrackFieldChange {
  id: number | null;
  track_id: number;
  field: string;
  old_value: unknown;
  new_value: unknown;
  source: string;
  changed_at: string;
  /** Shared by every row one batch wrote (DEC-063). */
  batch_id: string | null;
}

export interface TrackHistory {
  track_id: number;
  changes: TrackFieldChange[];
  limit: number;
}

/** What a batch did, in the counts a toast reads (ORG-07). */
export interface BatchResult {
  batch_id: string;
  operation: string;
  target: string;
  total: number;
  changed: number;
  unchanged: number;
  failed: number;
  cancelled: boolean;
  /**
   * M519: the entries an add-to-Collection made. Removing them (`removeCollectionEntries`) is
   * its undo. `undoable` is false for an add too big to list.
   */
  added_entry_ids?: number[];
  undoable?: boolean;
}

/** Either counts, when it applied inline, or a job to follow (DEC-063). */
export interface BatchOutcome {
  applied?: BatchResult;
  job_id?: string;
  id?: string;
  state?: string;
}

/**
 * A selection: the tracks in hand, or the query that names them (DEC-045).
 *
 * The query form is what keeps a 47,913-track operation from crossing the
 * bridge as 47,913 numbers.
 */
export interface BatchSelection {
  track_ids?: number[];
  query?: {
    q?: string;
    playlist_id?: number | null;
    scope?: "collection" | "smart";
    collection_id?: number | null;
    filters?: FilterRuleSet | null;
  };
  /**
   * Everything matching, minus the tracks taken back out (ORG-11, DEC-045).
   *
   * Select all and ctrl-click three tracks out again: the count on screen
   * says "minus these", and this is what makes the batch say the same. Only
   * meaningful beside `query` — a selection made of ids already lists what it
   * means, and the engine refuses both together.
   */
  exclude_track_ids?: number[];
}

export interface BatchOperation {
  kind:
    | "set_rating"
    | "set_favorite"
    | "add_tag"
    | "remove_tag"
    | "add_to_collection"
    | "remove_from_collection"
    // CLEAN-04's decisions, which take no value, and CLEAN-05's apply (the
    // field list) and hand edit ({ field, value }).
    | "accept_match"
    | "reject_match"
    | "apply_match"
    | "set_override";
  value?: number | boolean | null | string[] | { field: string; value: unknown };
}

export interface ActivityEvent {
  id: number | null;
  type: string;
  summary: string;
  detail: Record<string, unknown>;
  created_at: string;
}

export interface ActivityFeed {
  events: ActivityEvent[];
  /** Every event ever recorded, not the page length. */
  total: number;
  limit: number;
}

export interface LibrarySourceInfo {
  xml_path: string;
  imported_at: string;
  xml_modified_at: string | null;
  xml_size_bytes: number | null;
  track_count: number;
  playlist_count: number;
  /** Whether the export can still be read where it was imported from. */
  exists: boolean;
  /**
   * Whether it differs from the import, or null when that cannot be known —
   * the file is gone, or the import never recorded its state. Null means
   * "re-read it", never "assume unchanged".
   */
  changed: boolean | null;
}

export interface LibrarySummary {
  track_count: number;
  playlist_count: number;
  playlist_entry_count: number;
  library_empty: boolean;
  /** Null before any import has completed. */
  source: LibrarySourceInfo | null;
}

export interface LibraryImportStarted {
  job_id: string;
  id: string;
  state: string;
}

/** A preview or an apply, both of which run as background jobs (DEC-033). */
export interface LibraryRefreshStarted {
  job_id: string;
  id: string;
  state: string;
}

/** One track in a diff, named well enough to show in a list. */
export interface RefreshTrackSummary {
  rekordbox_track_id: string;
  title: string;
  artist: string;
  file_path: string;
}

/** A track whose Rekordbox fields differ, and which ones. */
export interface RefreshTrackChange {
  rekordbox_track_id: string;
  title: string;
  artist: string;
  /** Field name to `{ from, to }`. */
  fields: Record<string, { from: unknown; to: unknown }>;
  /** False when every difference is incidental, e.g. only the play count. */
  is_notable: boolean;
}

/** A track kept through a Rekordbox renumbering (DEC-002). */
export interface RefreshRelinkedTrack {
  rekordbox_track_id: string;
  previous_rekordbox_track_id: string;
  file_path: string;
}

export interface RefreshPlaylistSummary {
  rekordbox_path: string;
  kind: string;
  track_count: number;
}

export interface RefreshPlaylistChange extends RefreshPlaylistSummary {
  change: string;
  previous_track_count: number;
}

/**
 * An exact count with a bounded sample of what is in it.
 *
 * `count` is always the whole truth; `items` is capped so a diff over a large
 * collection stays a payload rather than a second copy of the library.
 * `truncated` says the two differ.
 */
export interface RefreshCategory<T> {
  count: number;
  items: T[];
  truncated: boolean;
}

/** Which Collections or Sets hold the tracks a refresh would delete, and how many. */
export interface RefreshReferences {
  collection_count: number;
  set_count: number;
  referenced_track_count: number;
  referenced_track_ids: number[];
  /**
   * The Collections themselves (ORG-13).
   *
   * Always as long as `collection_count`. A Collection a refresh emptied says
   * so rather than reading as one nobody has filled yet, and that needs the
   * ids rather than the arithmetic.
   */
  collection_ids: number[];
  has_references: boolean;
  /**
   * The rest of what a user authored on those tracks (DEC-011 as amended,
   * CLEAN-05). Each counts tracks, and a track carrying several is one
   * referenced track. Always sent: a sentence that names a kind has its
   * number.
   */
  collection_track_count: number;
  rated_track_count: number;
  tagged_track_count: number;
  reviewed_track_count: number;
  edited_track_count: number;
  /**
   * Sets as their own kind (PREP-02): how many of the tracks a Set holds, and
   * which Sets, beside `set_count`. The Collection counts never include a Set.
   */
  set_track_count: number;
  set_ids: number[];
}

/**
 * What a refresh would change, having changed nothing (DEC-032).
 *
 * Arrives as a preview job's `result`. `diff_id` is what an apply names, and
 * it is only good while the file is untouched — the engine refuses a stale one
 * rather than deleting on the strength of numbers that no longer hold.
 */
export interface RefreshDiff {
  diff_id: string;
  xml_path: string;
  is_empty: boolean;
  duration_seconds: number;
  /**
   * Whether the export was actually read (LIBRARY-12).
   *
   * False when the answer came from the file's recorded modified time and size
   * alone, which is what happens when nothing has touched it since the import —
   * reading a 50,000-track collection to be told nothing changed costs as much
   * as importing it. Only ever false on an empty diff, so it never accompanies
   * a claim that something changed.
   */
  contents_compared: boolean;
  computed_at: string;
  xml_modified_at: string | null;
  xml_size_bytes: number | null;
  tracks: {
    added: RefreshCategory<RefreshTrackSummary>;
    changed: RefreshCategory<RefreshTrackChange>;
    /** The deletions DEC-003 makes irreversible, and the reason for the preview. */
    removed: RefreshCategory<RefreshTrackSummary>;
    relinked: RefreshCategory<RefreshRelinkedTrack>;
    /** Changed tracks whose difference is more than incidental. A floor when truncated. */
    notable_changed_count: number;
    /**
     * Kept tracks whose cue points or beat grid differ (WAVE-04). One count,
     * shown as one line: marks are read-only copies of Rekordbox's, not
     * something a user would refuse (DEC-118). A diff of only these is still
     * one to apply.
     */
    marks_changed: number;
  };
  playlists: {
    added: RefreshCategory<RefreshPlaylistSummary>;
    changed: RefreshCategory<RefreshPlaylistChange>;
    removed: RefreshCategory<RefreshPlaylistSummary>;
  };
  references: RefreshReferences | null;
}

/** What an apply did. Arrives as the apply job's `result`. */
export interface RefreshApplied {
  diff_id: string;
  xml_path: string;
  track_count: number;
  tracks_inserted: number;
  /** M517: the library ids of the tracks the export added, for "Match the 12 new tracks". */
  new_track_ids?: number[];
  tracks_updated: number;
  /** Reported on its own because it is the irreversible number (DEC-003). */
  tracks_deleted: number;
  relinked_count: number;
  playlists: {
    nodes: number;
    playlists: number;
    folders: number;
    entries: number;
  };
  references: RefreshReferences;
  /** Cue points and grid markers written, and unreadable marks skipped (WAVE-04). */
  marks: MarksWritten;
  duration_seconds: number;
  summary_line: string;
}

/** What an import or refresh wrote of the tracks' marks (WAVE-04). */
export interface MarksWritten {
  cues: number;
  markers: number;
  /** Marks CuePoint does not know or cannot read: counted, never stored. */
  skipped: number;
}

export interface EngineJobSummary {
  id: string;
  type: string;
  state: JobState;
  created_at: string;
  updated_at: string;
  demo?: boolean;
  /** Same shape `progress_to_dict` sends for a running job. */
  progress?: Partial<ProgressInfo>;
  error?: { code?: string; message?: string };
}

export interface EngineJobList {
  jobs: EngineJobSummary[];
  /** Active jobs in total, regardless of the state filter or the limit. */
  active_count: number;
  /**
   * The engine's change counters, bumped when the library or the waveform cache is
   * rewritten, so a reader can tell that its copy is stale without a job to watch.
   * `discover` moves for Discover's own writes (runs, the Beatport catalog cache), which
   * leave `library` where it was; an engine older than it leaves it out.
   */
  revisions?: { library: number; waveforms: number; discover?: number };
}

/** The two thumbnail sizes the engine makes (CLEAN-09): a table row, the Inspector. */
export type ArtworkSize = "row" | "inspector";

/**
 * Clean (CLEAN-11).
 *
 * Mirrors `clean_api.py`'s explicit field lists, and `engineClient.ts`'s copy of
 * them; the desktop contract test compares the two. Every value a renderer
 * might offer a user to choose — a state, a signal, a key format — is spelled
 * here as the engine spells it.
 */
export type MatchState = "not_matched" | "no_match" | "needs_review" | "accepted" | "rejected";
export type FileStatus = "present" | "missing" | "unreadable" | "not_checked";
export type ArtworkState = "embedded" | "beatport" | "none" | "unknown";
export type DuplicateSignal = "path" | "beatport" | "text";
export type OverrideField = "key" | "bpm" | "genre" | "label" | "year";

/** A job Clean started, in the shape every job route answers with. */
export interface CleanJobStarted {
  job_id: string;
  id: string;
  state: string;
}

export interface MatchStarted extends CleanJobStarted {
  selected: number;
  excluded: number;
  planned: number;
  resumed_from: string | null;
  /** M510: another match is running, so this one waits for it (its job state is `queued`). */
  queued?: boolean;
}

/** One field Correct copies; the key is never one (it is replaced with `replace_key`). */
export type CorrectField = Exclude<OverrideField, "key">;

/** What `replace_key` did, present only when it was asked for. */
export type CorrectKeyOutcome = "replaced" | "not_yours" | "no_beatport_key";

/** One track corrected: the decision and the fields copied, as one act (C14). */
export interface CorrectOutcome {
  match: TrackMatchState;
  track: LibraryTrackRow;
  /** Reverting it is Undo; null when nothing changed. */
  batch_id: string | null;
  changed: boolean;
  applied: CorrectField[];
  skipped: CorrectField[];
  unchanged: CorrectField[];
  key: CorrectKeyOutcome | null;
}

/** A selection corrected: applied inline, or the job doing it. */
export interface CorrectBatchOutcome {
  applied?: BatchResult;
  job_id?: string;
  id?: string;
  state?: string;
}

/** One past search: a run and the resumes that finished it (C14). */
export interface MatchRun {
  job_id: string;
  created_at: string;
  label: string | null;
  rematch: boolean;
  selected: number;
  excluded: number;
  planned: number;
  done: number;
  found: number;
  waiting: number;
  not_found: number;
  rejected: number;
  disputed: number;
  /** Finished tracks whose search could not finish: not in `not_found`. */
  search_failed: number;
  status: "running" | "stopped" | "done";
  finished_at: string | null;
  latest_job_id: string;
  resume_job_id: string | null;
  /** Why a stopped run stopped ("Beatport did not answer"); null when the person stopped it. */
  stop_reason?: string | null;
}

export interface MatchJobs {
  jobs: MatchRun[];
  total: number;
}

/** Where one track of a review stands (the engine's words, `match_review.py`). */
export type ReviewStatus = "matched" | "to_check" | "not_found" | "search_failed";

/** The few facts of a candidate the review table draws. */
export interface ReviewCandidate {
  id: number;
  title: string | null;
  artists: string | null;
  mix: string | null;
  key: string | null;
  /** The match's key as the app shows it (Camelot, "8A"); null when it has none or it cannot be read. */
  key_camelot?: string | null;
  bpm: number | null;
  label: string | null;
  genre: string | null;
  release_year: number | null;
  score: number;
  guard_ok: boolean;
}

/** One track of the review table: what the engine found for it, whether it is ticked, and what differs. */
export interface ReviewTrack {
  track_id: number;
  title: string;
  artist: string;
  status: ReviewStatus;
  /** Whether its Beatport values will be synced: the person's own tick, else the engine's default. */
  ticked: boolean;
  /** Whether it has a Beatport match that could be ticked. */
  tickable: boolean;
  /** A newer search found a different best match than the decision the person made: the row is Check. */
  disputed: boolean;
  /** Where this row stands in the listing: read on from it with `after`. Ticks never move it. */
  cursor: string;
  candidate: ReviewCandidate | null;
  /** The fields that differ from the candidate: "title", "remix", "key", "bpm"... */
  differing: string[];
  /** The key the track showed before the match (Camelot), or null when it had none. */
  key?: string | null;
  /** Whose that key is: `yours` (a correction, which a match does not change), `file`, or null. */
  key_source?: "yours" | "file" | null;
  /** The genre the track had before the match, or null. */
  genre?: string | null;
}

/** Every track of a run (or playlist), for the Review table. */
export interface MatchReview {
  job_id: string | null;
  label: string | null;
  /** Every track of the review, whatever the page holds. */
  total: number;
  counts: Record<ReviewStatus, number>;
  /** How many tracks are ticked, of all of them. */
  ticked: number;
  /** With `tickedIds`: the id of every ticked track. */
  ids?: number[];
  /** With `tickedIds`: the ticked ids whose match is still To check (same order as `ids`). */
  to_check_ids?: number[];
  tracks: ReviewTrack[];
}

/** What a tick request is about: one run or one playlist; with neither, the whole library. */
export interface MatchTickScope {
  job_id?: string;
  playlist_id?: number;
}

/** What ticking or unticking tracks did. */
export interface MatchTicksOutcome {
  ticked: boolean;
  /** Tracks whose tick changed. Absent when it runs as a job: the job's result has it. */
  changed?: number;
  /** Tracks named that have no match and cannot be ticked. */
  skipped?: number;
  /** The batch the decisions were recorded under; null when nothing changed. Reverting it takes the ticks back. */
  batch_id: string | null;
  /** Present when more than a batch's worth of ticks run as a job; follow it, then read its result. */
  job_id?: string;
  id?: string;
}

export interface ResumableMatch {
  job_id: string;
  remaining: number;
  planned: number;
  selected: number;
  excluded: number;
  rematch: boolean;
  created_at: string;
  resumed_from: string | null;
}

export interface ResumableMatches {
  jobs: ResumableMatch[];
  total: number;
}

/** Where one track stands with Beatport, and who put it there (DEC-067). */
export interface TrackMatchState {
  track_id: number;
  state: MatchState;
  decided_by: "auto" | "user" | null;
  attempt_id: number | null;
  candidate_id: number | null;
  newer_attempt_id: number | null;
  disputed: boolean;
  decided_at: string | null;
}

/** One run of the matcher for one track: what was asked, what came back. */
export interface MatchAttempt {
  id: number;
  track_id: number;
  job_id: string | null;
  outcome: "matched" | "no_match" | "error";
  score: number | null;
  best_candidate_id: number | null;
  error: string | null;
  input: Record<string, unknown>;
  queries: unknown[];
  matcher_version: string | null;
  started_at: string;
  finished_at: string;
}

/** Everything the matcher scored, rejected candidates and their reasons included. */
export interface MatchCandidate {
  id: number;
  attempt_id: number;
  rank: number;
  is_winner: boolean;
  guard_ok: boolean;
  reject_reason: string | null;
  score: number;
  base_score: number | null;
  title_sim: number | null;
  artist_sim: number | null;
  bonus_year: number | null;
  bonus_key: number | null;
  beatport_track_id: string | null;
  url: string;
  title: string | null;
  artists: string | null;
  remixers: string | null;
  label: string | null;
  genre: string | null;
  subgenre: string | null;
  key: string | null;
  bpm: number | null;
  release_name: string | null;
  release_date: string | null;
  release_year: number | null;
  artwork_url: string | null;
  preview_url: string | null;
  query_index: number | null;
  query_text: string | null;
  candidate_index: number | null;
  elapsed_ms: number | null;
  /** The version its title names, as written: "Extended Mix" (CLEAN-12). */
  mix: string | null;
  /** How it differs from the track's imported values, answered by the engine. */
  differs: CandidateDifferences | null;
}

/**
 * Per field, whether a candidate differs from the track (CLEAN-12).
 *
 * `null` means one side has nothing to compare, which is not a difference. The
 * engine answers it, because the same key in two notations is not a difference
 * and only the engine knows the notations.
 */
export interface CandidateDifferences {
  title: boolean | null;
  artists: boolean | null;
  mix: boolean | null;
  remixers: boolean | null;
  label: boolean | null;
  genre: boolean | null;
  key: boolean | null;
  bpm: boolean | null;
  year: boolean | null;
}

/** A track's imported values: the side of the comparison candidates are marked against. */
export interface ComparedTrack {
  title: string;
  artist: string;
  mix: string | null;
  remixer: string | null;
  album: string | null;
  label: string | null;
  genre: string | null;
  key: string | null;
  bpm: number | null;
  year: number | null;
}

/**
 * Where "show in folder" can take a person for one track (CLEAN-12).
 *
 * The file itself when it exists; otherwise the nearest folder on its path that
 * does, and `null` when nothing on the path exists — the drive is gone.
 */
export interface TrackFolder {
  track_id: number;
  file_path: string;
  file_exists: boolean;
  folder: string | null;
}

export interface TrackMatches {
  track_id: number;
  track: ComparedTrack;
  state: TrackMatchState;
  /** The candidate the state points at: accepted, rejected, or proposed. */
  candidate: MatchCandidate | null;
  /** Newest first. */
  attempts: MatchAttempt[];
  total: number;
}

export interface AttemptCandidates {
  attempt_id: number;
  track_id: number;
  candidates: MatchCandidate[];
  total: number;
}

/** What searching Beatport by hand answers: the stored attempt's candidates, scored against the track. */
export interface MatchSearchAnswer extends Omit<AttemptCandidates, "candidates"> {
  /** Each scored against the track, with what differs in the review list's words. */
  candidates: Array<MatchCandidate & { differing?: string[] }>;
  /** The words searched, as kept. */
  query: string;
  /** Why the search itself failed (`network`, `signed_out`...); null when it answered, even with nothing. */
  failure: string | null;
  failure_message: string | null;
  state: TrackMatchState;
}

/** One track decided (`match`), or a selection applied inline or as a job. */
export interface DecisionOutcome {
  match?: TrackMatchState;
  applied?: BatchResult;
  job_id?: string;
  id?: string;
  state?: string;
}

/** One track applied (`track`, as the Library draws it), or a selection. */
export interface ApplyOutcome {
  track?: LibraryTrackRow;
  applied?: BatchResult;
  job_id?: string;
  id?: string;
  state?: string;
}

export interface FieldRevert {
  change_id: number;
  track_id: number;
  field: string;
  previous_value: unknown;
  restored_value: unknown;
  /** False when the field already held the value, so nothing was written. */
  changed: boolean;
}

/** ORG-07's batch result plus what a revert adds: the stale rows it skipped. */
export interface BatchRevertResult extends BatchResult {
  skipped: number;
  revert_of: string;
}

export interface BatchRevertOutcome {
  reverted?: BatchRevertResult;
  job_id?: string;
  id?: string;
  state?: string;
}

export interface FileCheckStarted extends CleanJobStarted {
  tracks: number;
}

/** A find in a folder that started; `folder` is the one the person chose in the native picker. */
export type FileFindStarted =
  | { canceled: true }
  | ({ canceled: false; folder: string } & FileCheckStarted);

/** What a finished find says (DEC-073): where each missing file is now. Nothing is relinked. */
export interface FileFindResult {
  folder: string;
  looked: number;
  truncated: boolean;
  found: Array<{ track_id: number; path: string }>;
  ambiguous: Array<{ track_id: number; count: number }>;
  not_found: number[];
}

/** Tracks one signal put together, as it is now (DEC-074). */
export interface DuplicateGroup {
  id: number;
  signal: DuplicateSignal;
  group_key: string;
  computed_at: string;
  track_ids: number[];
  dismissed: boolean;
}

/** A group as the listing answers it, with its members as Library rows (CLEAN-12). */
export interface ListedDuplicateGroup extends DuplicateGroup {
  members: LibraryTrackRow[];
  /** M152: the members now (the group's own `track_ids` is what was stored). */
  track_count?: number;
  /** M152: per member, the title words the others lack, in the order they appear. */
  differing?: Array<{ track_id: number; words: string[] }>;
  /** M152: a Beatport group whose members name different mixes: one match may be wrong. */
  mixes_differ?: boolean;
}

/** What Keep answers (M153): the group, now stored as "not duplicates", and the track kept. */
export interface DuplicateKept {
  group: DuplicateGroup;
  kept_track_id: number;
}

/** What the Library is holding that is not out in the world yet (M511). */
export interface LibraryPending {
  /** Values that differ from what the audio files hold. */
  values_not_in_files: number;
  /** Changes to exported fields since the last Rekordbox export wrote its file. */
  changes_not_exported: number;
  /** When that export finished; null before the first. */
  last_export_at: string | null;
}

export interface DuplicateGroupList {
  groups: ListedDuplicateGroup[];
  /** Every group, whatever page was asked for. */
  total: number;
  /** M155: the tracks in every group, each once. */
  track_total?: number;
  /** Null when every group was asked for. */
  limit: number | null;
  offset: number;
}

export interface DuplicateScanStarted extends CleanJobStarted {
  signals: DuplicateSignal[];
}

export interface ArtworkScanStarted extends CleanJobStarted {
  tracks: number;
  fetch_beatport: boolean;
}

/** What a tag write writes (DEC-070). Absent options take the engine's defaults. */
export interface TagWriteOptions {
  key_format?: "normal" | "camelot" | "short";
  write_key?: boolean;
  write_year?: boolean;
  write_bpm?: boolean;
  write_label?: boolean;
  write_genre?: boolean;
  write_comment?: boolean;
  comment_text?: string;
  /** Off by default: putting a picture into a file is something a person asks for. */
  embed_missing_artwork?: boolean;
  /** Keep a value the file already holds; write only into empty fields. */
  keep_existing?: boolean;
}

/** What a tag write would do, before it does anything. A write names `preview_id`. */
export interface TagWritePreview {
  preview_id: string;
  options: Required<TagWriteOptions>;
  total: number;
  /** Files a write will change. */
  files: number;
  /** For each field, artwork included, how many files it will be written into. */
  fields: Record<string, number>;
  /** For each reason, how many files will be skipped, with a few examples. */
  skipped: Record<
    string,
    { count: number; examples: Array<{ track_id: number | null; file_path: string }> }
  >;
  field_skipped: Record<string, Record<string, number>>;
  /** A bounded sample of what changes, file by file. */
  changes: Array<{
    track_id: number;
    file_path: string;
    fields: Record<string, { from: string | null; to: string }>;
    artwork: boolean;
  }>;
  cancelled: boolean;
  computed_at: string;
  duration_seconds: number;
  summary_line: string;
  /** Per field, the files a choice would fill and the files it would replace. */
  field_choices: TagFieldChoices;
}

export interface FieldChoiceCounts {
  /** Files holding a different value now. */
  replace: number;
  /** Files whose value is empty now. */
  fill: number;
}

export interface TagFieldChoices {
  /** The key, counted in each notation. */
  key: Record<"normal" | "camelot" | "short", FieldChoiceCounts>;
  year: FieldChoiceCounts;
  bpm: FieldChoiceCounts;
  label: FieldChoiceCounts;
  genre: FieldChoiceCounts;
  /** Only when the preview asked to write the comment. */
  comment?: FieldChoiceCounts;
  /** Only when the preview asked to embed missing artwork; fill only. */
  artwork?: { fill: number };
}

/** What a kept preview would change for some options, counted without reading a file. */
export interface TagCountOutcome {
  files: number;
  fields: Record<string, number>;
}

export interface CleanPlaylistCounts {
  track_count: number;
  not_matched: number;
  waiting: number;
  accepted: number;
  rejected: number;
  no_match: number;
  unsaved: number;
  /** The match job working on this playlist now, counted from its own tracks; only the playlist being matched. */
  running: { job_id: string; done: number; total: number } | null;
  /** Started in the running match but not reached yet: it waits its turn. */
  queued?: boolean;
}

export interface CleanPlaylistStatus extends CleanPlaylistCounts {
  id: number;
  name: string;
  path: string;
  /** Always sent by the engine. Written to the files: at least one track's values went in and nothing is left unsaved. */
  synced?: boolean;
  /** When the latest such write finished (ISO), or null when the playlist is not synced. */
  synced_at?: string | null;
}

export interface CleanPlaylists {
  playlists: CleanPlaylistStatus[];
  whole_library: CleanPlaylistCounts;
}

export interface TagPreviewOutcome {
  /** Present when the preview was answered inline. */
  preview?: TagWritePreview;
  /** Present, with the job's identity, when it runs as a job. */
  preview_id?: string;
  job_id?: string;
  id?: string;
  state?: string;
}

export interface TagWriteStarted extends CleanJobStarted {
  preview_id: string;
}

export interface TagRestoreStarted extends CleanJobStarted {
  /** Recorded writes the restore will undo. */
  writes: number;
  /** Of those, written by a job the engine never saw finish. */
  unconfirmed: number;
  restored_job_id: string | null;
  track_id: number | null;
}

export interface TagWriteProblem {
  track_id: number | null;
  file_path: string;
  field: string | null;
  message: string;
}

/** A tag write job's answer, from its results. */
export interface TagWriteResult {
  job_id: string;
  preview_id: string;
  total: number;
  completed: number;
  written: number;
  failed: number;
  skipped: Record<string, number>;
  fields: Record<string, number>;
  field_skipped: Record<string, Record<string, number>>;
  failed_fields: number;
  problems: TagWriteProblem[];
  problems_truncated: boolean;
  cancelled: boolean;
  duration_seconds: number;
  summary_line: string;
}

/** A tag restore job's answer, from its results. */
export interface TagRestoreResult {
  job_id: string;
  restored_job_id: string | null;
  track_id: number | null;
  total: number;
  completed: number;
  restored: number;
  already: number;
  skipped: number;
  failed: number;
  files: number;
  problems: TagWriteProblem[];
  problems_truncated: boolean;
  cancelled: boolean;
  duration_seconds: number;
  summary_line: string;
}

/** One row of the record of what a tag write replaced in a file. */
export interface FileWriteRecord {
  id: number;
  job_id: string;
  track_id: number | null;
  file_path: string;
  field: string;
  old_value: unknown;
  /** False when the file was never read, so there is nothing to restore. */
  old_value_read: boolean;
  new_value: unknown;
  outcome: "written" | "skipped" | "failed" | "restored";
  reason: string | null;
  written_at: string;
  /** A write that may not have happened: the engine stopped before confirming it. */
  pending: boolean;
  restore_of: number | null;
}

export interface TagWriteRecord {
  job_id: string | null;
  track_id: number | null;
  writes: FileWriteRecord[];
  total: number;
  unconfirmed: number;
  restorable: number;
  restorable_unconfirmed: number;
  limit: number;
  offset: number;
}

/** One Library Health count and the rules that produced it (DEC-075). */
export interface HealthCount {
  id: string;
  label: string;
  count: number;
  rules: FilterRuleSet;
}

/** A scan behind the counts, and when it last ran; null when it never has (CLEAN-12). */
export interface HealthDetection {
  id: string;
  label: string;
  /** The job that runs it again. */
  job_type: string;
  last_run_at: string | null;
  last_summary: string | null;
}

/** A disconnected drive or share, as one finding rather than thousands (DEC-073). */
export interface UnavailableRoot {
  root: string;
  tracks: number;
  summary: string;
}

export interface LibraryHealth {
  track_count: number;
  counts: HealthCount[];
  detections: HealthDetection[];
  unavailable_roots: UnavailableRoot[];
}

// ---------------------------------------------------------------------------
// Statistics over the wire (STATS-02, STATS-03, STATS-04)
//
// Mirrors `statistics_api.py` and the service's `to_dict` answers. The Python
// contract test holds these interfaces to the real payloads.
// ---------------------------------------------------------------------------

/** A tracks count and the rules that open exactly those tracks in the Library. */
export interface StatisticsCount {
  count: number;
  rules: FilterRuleSet;
}

export interface StatisticsTrack {
  id: number;
  title: string;
  artist: string;
  plays: number;
  /** The key the Library shows (Camelot), or null. */
  key: string | null;
  /** The BPM the Library shows, or null. */
  bpm: number | null;
}

export interface StatisticsArtist {
  name: string;
  name_key: string;
  plays: number;
  tracks: number;
  rules: FilterRuleSet;
  /** True when `rules` open more tracks than were counted (since a date or a read). */
  opens_more: boolean;
}

export interface StatisticsLabel {
  name: string;
  label_key: string;
  plays: number;
  tracks: number;
  rules: FilterRuleSet;
  opens_more: boolean;
}

export interface StatisticsGenre {
  name: string;
  genre_key: string;
  plays: number;
  tracks: number;
  rules: FilterRuleSet;
  opens_more: boolean;
}

/** An artist and the tracks it has in the scope (the Library tab's list). */
export interface StatisticsArtistTracks {
  name: string;
  name_key: string;
  tracks: number;
  rules: FilterRuleSet;
}

/** A label and the tracks it has in the scope. */
export interface StatisticsLabelTracks {
  name: string;
  label_key: string;
  tracks: number;
  rules: FilterRuleSet;
}

export interface StatisticsPlays {
  since: string | null;
  since_clamped: boolean;
  history_from: string | null;
  last_read: string | null;
  /** That read's id: what `sinceRead` takes for "since your last refresh". */
  last_read_id: number | null;
  tracks: StatisticsTrack[];
  artists: StatisticsArtist[];
  labels: StatisticsLabel[];
  genres: StatisticsGenre[];
  never_played: StatisticsCount;
  unknown: StatisticsCount;
}

/** `library`, `collection:<id>` or `playlist:<id>`. */
export type StatisticsScope = string;

export interface StatisticsPlaysParams {
  limit?: 10 | 25 | 50 | 100 | 200;
  /** A local day, YYYY-MM-DD; sent with `tz`. */
  since?: string;
  /** The UTC offset at local midnight of `since`, as +HH:MM or -HH:MM. */
  tz?: string;
  /** A history read's id: counts the rises at it and after it. */
  sinceRead?: string;
  scope?: StatisticsScope;
}

/** One bar of a spread; `rules` is null where no rule can open it. */
export interface StatisticsBucket {
  label: string;
  value: string | number | null;
  count: number;
  rules: FilterRuleSet | null;
}

/** A line beside the bars: tracks with no value, or no file. */
export interface StatisticsLine {
  label: string;
  count: number;
  rules: FilterRuleSet | null;
}

export interface StatisticsSpread {
  buckets: StatisticsBucket[];
  unknown: StatisticsLine;
  /** Loudness only: tracks with no present file. */
  no_file?: StatisticsLine;
  total: number;
}

export interface StatisticsSpreads {
  scope: StatisticsScope;
  total: number;
  /** The scope's lengths added; tracks with no length add none. */
  total_seconds: number;
  /** The mean length of the tracks that have one, or null. */
  average_seconds: number | null;
  /** The mean of the BPMs above zero (one decimal), or null. */
  average_bpm: number | null;
  artists: StatisticsArtistTracks[];
  labels: StatisticsLabelTracks[];
  genre: StatisticsSpread;
  tempo: StatisticsSpread;
  year: StatisticsSpread;
  date_added: StatisticsSpread;
  rating: StatisticsSpread;
  loudness: StatisticsSpread;
}

export type StatisticsFileState = "present" | "missing" | "unreadable" | "not_checked";
export type StatisticsMatchState =
  | "accepted"
  | "needs_review"
  | "rejected"
  | "no_match"
  | "not_matched";

export interface StatisticsAnalyzed {
  analyzed: number;
  failed: number;
  waiting: number;
  no_file: number;
}

export type StatisticsOtherState = "duplicates" | "disputed" | "no_artwork";

export interface StatisticsHealth {
  scope: StatisticsScope;
  total: number;
  files: Record<StatisticsFileState, StatisticsCount>;
  beatport: Record<StatisticsMatchState, StatisticsCount>;
  analyzed: StatisticsAnalyzed;
  checked_at: string | null;
  /** Clean's duplicate, changed-since-decided and no-artwork rules over the scope. */
  other: Record<StatisticsOtherState, StatisticsCount>;
  /** When the cover art was last read; the library's, not the scope's. */
  artwork_checked_at: string | null;
  /** Tracks with new values not in their files yet (the Save bar's count). */
  not_synced: StatisticsCount;
}

export type ReviewExportFormat = "csv" | "json" | "excel";

export interface ReviewExportResult {
  file_path: string;
  format: ReviewExportFormat;
  count: number;
  columns: string[];
}

// --- The Rekordbox export (EXPORT-06) ----------------------------------------
// Not the CSV, JSON and Excel export above (`ReviewExportResult`): every name
// here says Rekordbox, as the routes under /api/v1/rekordbox-export/ do.

/** The three key notations an export can write (DEC-089); `normal` is classic. */
export type RekordboxKeyFormat = "normal" | "camelot" | "short";

/** The six values an export can rewrite on a track, in the export's order. */
export type RekordboxExportField = "key" | "bpm" | "genre" | "label" | "year" | "rating";

/** The source file as the import recorded it, beside how it is now (DEC-082). */
export interface RekordboxExportSourceState {
  path: string;
  /** `null` when the import recorded nothing to compare with: not "unchanged". */
  stale: boolean | null;
  signals: Array<"mtime" | "size">;
  recorded_modified_at: string | null;
  actual_modified_at: string | null;
  recorded_size_bytes: number | null;
  actual_size_bytes: number | null;
}

/** One playlist an export would append. */
export interface RekordboxExportPlaylistPreview {
  collection_id: number;
  kind: "collection" | "smart" | "set";
  name: string;
  /** Where it would land, the parent folder included: `CuePoint/Gigs/Saturday`. */
  path: string;
  entry_count: number;
  dropped_count: number;
  requested_count: number;
}

/** Everything an export would do, before it is asked to (DEC-084). */
export interface RekordboxExportPreview {
  source: RekordboxExportSourceState;
  key_format: RekordboxKeyFormat;
  track_count: number;
  changed_track_count: number;
  fields_changed: Partial<Record<RekordboxExportField, number>>;
  changed_fields: RekordboxExportField[];
  unknown_track_count: number;
  absent_track_count: number;
  /** `null` when no track has ever been checked (DEC-088): not zero. */
  missing_file_count: number | null;
  file_check_known: boolean;
  dropped_reference_count: number;
  changes_nothing: boolean;
  playlists: RekordboxExportPlaylistPreview[];
  playlist_folder: string | null;
  playlist_folder_renamed: boolean;
}

/** The refusals a person can act on, each with its own next step. */
export type RekordboxExportRefusalCode =
  | "REKORDBOX_EXPORT_SOURCE_REFUSED"
  | "REKORDBOX_EXPORT_DESTINATION_REFUSED"
  | "LIBRARY_BUSY"
  | "REKORDBOX_EXPORT_PREVIEW_SUPERSEDED";

export type RekordboxExportSourceReason =
  | "source_never_imported"
  | "source_missing"
  | "source_unreadable"
  | "source_invalid";

export type RekordboxExportDestinationReason =
  | "destination_blank"
  | "destination_is_source"
  | "destination_not_xml"
  | "destination_is_folder"
  | "destination_folder_missing";

/**
 * A refusal, as a value rather than a rejection. A rejection crosses IPC as
 * its message alone, and the reason is what says which next step to offer.
 */
export interface RekordboxExportRefusal {
  code: RekordboxExportRefusalCode;
  message: string;
  reason: RekordboxExportSourceReason | RekordboxExportDestinationReason | null;
  path: string | null;
  /** For `LIBRARY_BUSY`: the job holding the library, to follow it. */
  job_id: string | null;
  job_type: string | null;
}

/** A preview, or the refusal that stands in its place. Exactly one is set. */
export interface RekordboxExportPreviewAnswer {
  preview: RekordboxExportPreview | null;
  refusal: RekordboxExportRefusal | null;
}

/** An export started as a job: what it will write, as the engine validated it. */
export interface RekordboxExportStarted {
  job_id: string;
  id: string;
  state: string;
  collection_ids: number[];
  key_format: RekordboxKeyFormat;
  destination_path: string;
}

/** A started export, or the refusal that stands in its place. Exactly one is set. */
export interface RekordboxExportStartAnswer {
  started: RekordboxExportStarted | null;
  refusal: RekordboxExportRefusal | null;
}

/** What a finished export job answers with, as its result. */
export interface RekordboxExportResult {
  export_id: number;
  outcome: "written" | "cancelled" | "failed";
  destination_path: string;
  /** M512: where the previous file at the destination was kept, or null when there was none. */
  backup_path: string | null;
  source_path: string;
  source_stale: boolean;
  key_format: RekordboxKeyFormat;
  track_count: number;
  changed_track_count: number;
  fields: RekordboxExportField[];
  missing_file_count: number | null;
  dropped_reference_count: number;
  playlist_count: number;
  error: string | null;
  summary: string;
  report: RekordboxExportPreview | null;
}

/** One playlist an export wrote, as it was written (DEC-086). */
export interface RekordboxExportPlaylistRecord {
  id: number;
  /** The Collection it came from, which may since have been deleted. */
  collection_id: number | null;
  kind: "collection" | "smart" | "set";
  name: string;
  path: string;
  entry_count: number;
  dropped_count: number;
  requested_count: number;
  /** A Smart Collection's rules as they were resolved; `null` for a Collection. */
  rules: FilterRuleSet | null;
}

/** One export as recorded: what CuePoint wrote, not what is on disk now. */
export interface RekordboxExportRecord {
  id: number;
  job_id: string | null;
  started_at: string;
  finished_at: string | null;
  outcome: "written" | "cancelled" | "failed";
  destination_path: string;
  source_path: string;
  source_stale: boolean;
  key_format: RekordboxKeyFormat;
  track_count: number;
  changed_track_count: number;
  fields: RekordboxExportField[];
  missing_file_count: number | null;
  file_check_known: boolean;
  dropped_reference_count: number;
  error: string | null;
  playlists: RekordboxExportPlaylistRecord[];
}

/** What the next export starts from: the last one that wrote (DEC-083). */
export interface RememberedRekordboxExport {
  /** The folder only, never the file name, so no export overwrites the last. */
  folder: string | null;
  folder_exists: boolean;
  key_format: RekordboxKeyFormat;
  export_id: number | null;
}

export interface RekordboxExportHistory {
  exports: RekordboxExportRecord[];
  limit: number;
  remembered: RememberedRekordboxExport;
}

/** The file a person chose in the save dialog, or that they chose none. */
export type RekordboxExportDestinationChoice =
  | { canceled: true }
  | { canceled: false; filePath: string };

// ---------------------------------------------------------------------------
// Discover (DISCOVER-09)
//
// Mirrors `discover_api.py` and the models it serializes. Declared twice, here
// and in the other process's copy, because neither can import the other's;
// `desktopContract.test.ts` holds the two copies together, and
// `test_discover_contract.py` holds them to what the engine actually sends.
//
// Every Discover method answers a `DiscoverAnswer`. A refusal a person can act
// on — no token, a token Beatport rejected, a job already running, a run that
// is gone, a value the engine refused — comes back as a value, because a
// rejected IPC promise reaches the renderer as its message alone (EXPORT-06).
// ---------------------------------------------------------------------------

/** DISCOVER-01's classes of Beatport failure, which every empty state is drawn from (DEC-098). */
export type BeatportErrorClass = "no_token" | "rejected" | "forbidden" | "rate_limited" | "unavailable";

/** The codes a Discover refusal can carry; any other failure throws. */
export type DiscoverRefusalCode =
  | "BEATPORT_REFUSED"
  | "INVALID_REQUEST"
  | "DISCOVER_BUSY"
  | "DISCOVERY_RUN_NOT_FOUND"
  | "DISCOVERY_RUN_RUNNING"
  | "TRACK_NOT_FOUND"
  | "DISCOVER_LIST_NOT_FOUND"
  | "DISCOVER_LIST_NAME_TAKEN";

export interface DiscoverRefusal {
  code: DiscoverRefusalCode;
  message: string;
  /** For `BEATPORT_REFUSED`: which class, and so which empty state and action. */
  reason: BeatportErrorClass | null;
  /** For `rate_limited`: the seconds Beatport asked for, when it said. */
  retry_after: number | null;
  /** For `DISCOVER_BUSY`: the job already running, to follow instead. */
  job_id: string | null;
  job_type: string | null;
}

/** An answer, or the refusal standing in for it. */
export type DiscoverAnswer<T> =
  | { value: T; refusal: null }
  | { value: null; refusal: DiscoverRefusal };

export type DiscoverOwnedFilter = "hide" | "only" | "all";
export type DiscoverRunSort = "position" | "release_date" | "artist" | "title";
export type WantlistSort = "added_at" | "release_date" | "artist" | "title";
export type DiscoverSortDirection = "asc" | "desc";
export type DiscoverRunOutcome = "succeeded" | "cancelled" | "failed";
export type DiscoverSourceType = "chart" | "label_release" | "artist_release";
export type DiscoverBeatportState = "ok" | "no_token" | "rejected" | "forbidden" | "rate_limited" | "unavailable";
export type DiscoverJobType =
  | "discovery"
  | "beatport_playlist"
  | "beatport_resolve"
  | "follows_check";
export type WantlistAction = "added" | "removed" | "noted" | "bought" | "unbought";
export type EntityKind = "artist" | "label";
export type EntityIdentity = "beatport" | "name";
export type EntityBeatportState =
  | "ok"
  | "no_token"
  | "rejected"
  | "forbidden"
  | "rate_limited"
  | "unavailable"
  | "name_only";
export type EntityNameOnlyReason = "not_resolved" | "shared" | "not_on_beatport";
export type EntityAction = "settings" | "resolve";
export type SimilarKeyNotation = "classic" | "camelot";

/** Whether a Beatport token is configured and Beatport took it; never the token. */
export interface DiscoverBeatportStatus {
  configured: boolean;
  state: DiscoverBeatportState;
  message: string | null;
  retry_after: number | null;
}

export interface DiscoverGenre {
  id: number;
  name: string;
  slug: string;
}

/** The Library's facet over a name field, as `Facet.to_dict` sends it. */
export interface DiscoverFacet {
  field: string;
  values: LibraryFacetValue[];
  truncated: boolean;
  total_values: number;
}

/** What a new run and a push start from when nothing is chosen. */
export interface DiscoverDefaults {
  genre_ids: number[];
  charts_from: string;
  charts_to: string;
  new_releases_days: number;
  playlist_name: string;
}

/** The engine's bounds, so a form refuses what the engine would. */
export interface DiscoverLimits {
  max_genres: number;
  max_window_days: number;
  max_runs: number;
  max_run_window: number;
  max_entity_window: number;
  max_change: number;
  max_playlist_tracks: number;
  max_playlist_name_length: number;
  max_note_length: number;
  max_similar: number;
}

/** What a resolve started now would read: the resolve prompt's count. */
export interface DiscoverResolvePlan {
  owned: number;
  to_read: number;
}

export interface DiscoverOptions {
  beatport: DiscoverBeatportStatus;
  genres: DiscoverGenre[];
  artists: DiscoverFacet;
  labels: DiscoverFacet;
  defaults: DiscoverDefaults;
  limits: DiscoverLimits;
  resolve: DiscoverResolvePlan;
  index_current: boolean;
}

/** An artist or label scope as a run recorded it. `picked` null is the whole library. */
export interface DiscoverRunScope {
  picked: string[] | null;
  count: number;
  linked_ids: number;
}

export interface DiscoverRunParams {
  genre_ids: number[];
  charts_from: string | null;
  charts_to: string | null;
  new_releases_days: number | null;
  releases_from: string | null;
  releases_to: string | null;
  artists: DiscoverRunScope;
  labels: DiscoverRunScope;
  /** Whether the dig also read charts by regular Beatport users (no linked artist). */
  include_user_charts: boolean;
}

export interface DiscoverRun {
  id: number;
  job_id: string | null;
  started_at: string;
  finished_at: string | null;
  outcome: DiscoverRunOutcome | null;
  running: boolean;
  params: DiscoverRunParams;
  labels_in_scope: number;
  labels_resolved: number;
  artists_in_scope: number;
  charts_read: number;
  releases_read: number;
  tracks_found: number;
  error: string | null;
  error_class: BeatportErrorClass | null;
}

export interface DiscoverRunList {
  runs: DiscoverRun[];
  total: number;
  limit: number;
  offset: number;
}

export interface DiscoverScopeName {
  key: string;
  name: string;
}

/** A run with the artists and labels its scope resolved to: what it looked for. */
export interface DiscoverRunHeader {
  run: DiscoverRun;
  artists: DiscoverScopeName[];
  labels: DiscoverScopeName[];
}

/** One Beatport track as every Beatport table sends it: a run, the wantlist, a page. */
export interface BeatportTrackRow {
  beatport_track_id: number;
  title: string;
  mix_name: string | null;
  url: string;
  label_id: number | null;
  label_name: string | null;
  label_key: string | null;
  release_id: number | null;
  release_name: string | null;
  release_date: string | null;
  bpm: number | null;
  key: string | null;
  genre_id: number | null;
  genre_name: string | null;
  fetched_at: string;
  artists: string[];
  remixers: string[];
  owned: boolean;
  on_wantlist: boolean;
  /** Whether the engine holds a release cover for it (asked for with kind "track"; never a URL). */
  has_art: boolean;
}

/** One reason a run found a track. */
export interface DiscoverRunSource {
  source_type: DiscoverSourceType;
  source_id: number;
  source_name: string | null;
  source_url: string | null;
  matched_on: string;
}

export interface DiscoverRunTrackRow extends BeatportTrackRow {
  position: number;
  sources: DiscoverRunSource[];
}

/** The window a run's page answers, echoed so a late answer can be told apart. */
export interface DiscoverRunTracksWindow {
  owned: DiscoverOwnedFilter;
  sort: DiscoverRunSort;
  dir: DiscoverSortDirection;
  offset: number;
  limit: number;
}

export interface DiscoverRunTracksPage {
  run_id: number;
  rows: DiscoverRunTrackRow[];
  total: number;
  tracks: number;
  owned: number;
  /** "N owned tracks hidden" (DEC-092): owned tracks the filter leaves out. */
  hidden: number;
  window: DiscoverRunTracksWindow;
}

export interface DiscoverRunDeleted {
  id: number;
  deleted: boolean;
}

/** What a card is: a chart, a chosen artist, or a chosen label. */
export type DiscoverGroupKind = "chart" | "artist" | "label";
/** Which charts a dig read: the chosen artists', every library artist's, or the genres' general ones. */
export type DiscoverChartsMode = "artists" | "library" | "genre";
/** The rows a dig's cards are shown in. */
export type DiscoverGroupRowId = "charts" | "genre_charts" | "artists" | "labels";

/** One card of a dig's results. Its picture is `has_art`: the engine never sends Beatport's URL. */
export interface DiscoverGroupCard {
  kind: DiscoverGroupKind;
  key: string;
  name: string;
  /** For a chart, who made it. */
  curator: string | null;
  tracks: number;
  owned: number;
  /** For an artist: how many of their charts the dig read. */
  charts: number;
  /** For an artist or a label: how many tracks it found as new releases. */
  new: number;
  has_art: boolean;
}

export interface DiscoverGroupRow {
  id: DiscoverGroupRowId;
  cards: DiscoverGroupCard[];
}

/** A dig's results as rows of cards; `grouped` is false for a dig made before cards, which is one list. */
export interface DiscoverRunGroups {
  run_id: number;
  grouped: boolean;
  charts_mode: DiscoverChartsMode | null;
  rows: DiscoverGroupRow[];
  /** What the dig left out on purpose (a cap), in words. */
  notes: string[];
  tracks: number;
  owned: number;
}

/** A card named in a request. */
export interface DiscoverGroupRef {
  kind: DiscoverGroupKind;
  key: string;
}

/** What ticking some cards would add: distinct tracks and how many are already owned. */
export interface DiscoverGroupSummary {
  run_id: number;
  cards: number;
  tracks: number;
  owned: number;
}

/** One of the user's own Beatport playlists. */
export interface BeatportPlaylistChoice {
  id: string;
  name: string;
}

export interface BeatportPlaylists {
  playlists: BeatportPlaylistChoice[];
}

/** Which kind of name a saved list holds. */
export type DiscoverListKind = "artist" | "label";

/** A saved, named list of the artists or labels a dig looks for. */
export interface DiscoverList {
  id: number;
  kind: DiscoverListKind;
  name: string;
  /** The names the Library's facets send, in the order saved. */
  members: string[];
  created_at: string;
  updated_at: string;
}

export interface DiscoverLists {
  lists: DiscoverList[];
}

export interface DiscoverListDeleted {
  id: number;
  deleted: boolean;
}

/** A job a Discover route started; progress and results are the job routes'. */
export interface DiscoverJobStarted {
  id: string;
  type: DiscoverJobType;
  state: "queued" | "running" | "succeeded" | "failed" | "cancelled";
}

/** A wantlist entry. Bought is the user's mark, owned the library's (DEC-093). */
export interface WantlistRow extends BeatportTrackRow {
  note: string | null;
  added_at: string;
  bought_at: string | null;
  added_from_run_id: number | null;
}

export interface WantlistWindow {
  owned: DiscoverOwnedFilter;
  bought: DiscoverOwnedFilter;
  sort: WantlistSort;
  dir: DiscoverSortDirection;
  offset: number;
  limit: number;
}

export interface WantlistPage {
  rows: WantlistRow[];
  total: number;
  entries: number;
  owned: number;
  bought: number;
  window: WantlistWindow;
}

/** What one wantlist call did, and a sentence saying so. */
export interface WantlistChange {
  action: WantlistAction;
  changed: number[];
  unchanged: number[];
  not_listed: number[];
  not_found: number[];
  read_from_beatport: number;
  message: string;
}

/** One followed artist or label, with how many of its tracks are new to the user (DEC-317). */
export interface FollowRow {
  kind: EntityKind;
  beatport_id: number;
  name: string;
  followed_at: string;
  /** ISO date; releases after it are new unless their ids were recorded as seen at the last mark. */
  seen_through: string;
  /** New tracks in the cache that the library does not own. */
  new_count: number;
  /** Tracks of the period asked for that the library does not own, seen or not; `new_count` without one. */
  count: number;
  /** When its listing was last read from Beatport; null when never. */
  checked_at: string | null;
  /** Why its last check failed, when it did; held for the life of the engine. */
  state: FollowRefusal | null;
  /** Whether a picture is known or can still be asked for; the picture itself comes by `getDiscoveryEntityArt`. */
  has_art: boolean;
}

/** Beatport's answer to a follow's last check, when it was a refusal (DEC-098). */
export interface FollowRefusal {
  state: EntityBeatportState;
  message: string;
}

/** `GET follows`: from the cache only. `new_count` counts each new track once, as the feed's total does; a track by two follows is in both rows' counts. */
export interface FollowsList {
  follows: FollowRow[];
  new_count: number;
  /** The period's tracks the library does not own, each once; `new_count` without a period. */
  count: number;
  period: FollowPeriod;
}

/** A period of release dates (ISO); both null for "new since you last looked". */
export interface FollowPeriod {
  since: string | null;
  until: string | null;
}

/** A library artist or label linked to exactly one Beatport id, offered to follow. */
export interface FollowSuggestion {
  kind: EntityKind;
  beatport_id: number;
  name: string;
  /** How many of the library's tracks are by or on it. */
  track_count: number;
  followed: boolean;
  /** Whether a picture is known or can still be asked for (DEC-318). */
  has_art: boolean;
}

export interface FollowSuggestions {
  suggestions: FollowSuggestion[];
}

/** A Beatport artist or label found by name; `track_count` is null when the library links none to it alone. */
export interface FollowSearchResult extends Omit<FollowSuggestion, "track_count"> {
  track_count: number | null;
}

/** `GET follows/search`: one Beatport request; a refusal is the state, with no results. */
export interface FollowSearch {
  state: EntityBeatportState;
  message: string;
  results: FollowSearchResult[];
}

/** Which follow a feed track came from. */
export interface FollowSource {
  kind: EntityKind;
  beatport_id: number;
  name: string;
}

/** A feed track: the shape every Beatport table sends, with the follows it came from. */
export interface FollowFeedRow extends BeatportTrackRow {
  follows: FollowSource[];
  /** Not seen yet: released after the follow was last looked at, and not among what it showed. */
  new: boolean;
}

/** A follow whose last check Beatport refused. */
export interface FollowFeedState {
  kind: EntityKind;
  beatport_id: number;
  state: EntityBeatportState;
  message: string;
}

export interface FollowFeedWindow {
  kind: EntityKind | null;
  beatport_id: number | null;
  owned: DiscoverOwnedFilter;
  offset: number;
  limit: number;
  since: string | null;
  until: string | null;
}

/** `GET follows/feed`: new tracks (or a period's), newest release first, from the cache only. */
export interface FollowFeed {
  rows: FollowFeedRow[];
  /** Rows after the owned filter, across every window. */
  total: number;
  /** Of `total`, the new ones. */
  new_total: number;
  /** Owned tracks the default filter hid; 0 unless owned is "hide". */
  hidden_owned: number;
  /** When the oldest listing was read; null when any follow has none yet. */
  checked_at: string | null;
  /** How many follows have no listing yet. */
  unchecked: number;
  states: FollowFeedState[];
  follow_count: number;
  window: FollowFeedWindow;
}

/** What following or unfollowing did. `follow` comes with an add. */
export interface FollowChange {
  changed: boolean;
  followed: boolean;
  follow?: {
    kind: EntityKind;
    beatport_id: number;
    name: string;
    followed_at: string;
    seen_through: string;
  };
}

/** What marking seen did: how many follows moved, and to which date. */
export interface FollowSeenChange {
  changed: number;
  seen_through: string;
}

export interface FollowCheckFailure {
  kind: EntityKind;
  beatport_id: number;
  name: string;
  state: EntityBeatportState;
  message: string;
}

/** How a check ended: "ok", cancelled, or the Beatport answer that stopped it (the same for every follow). */
export type FollowCheckOutcome =
  | "ok"
  | "no_token"
  | "cancelled"
  | "rate_limited"
  | "rejected"
  | "forbidden"
  | "unavailable";

/** A follows check job's result. `no_token` also fails the job with BEATPORT_NO_TOKEN. */
export interface FollowCheckResult {
  outcome: FollowCheckOutcome;
  state: FollowCheckOutcome;
  checked: number;
  from_cache: number;
  failed: FollowCheckFailure[];
  total: number;
}

/** A discovery job's result: the run as it ended, without its scope. */
export interface DiscoveryRunResult {
  id: number;
  job_id: string | null;
  started_at: string;
  finished_at: string | null;
  outcome: DiscoverRunOutcome | null;
  labels_in_scope: number;
  labels_resolved: number;
  artists_in_scope: number;
  charts_read: number;
  releases_read: number;
  tracks_found: number;
  error: string | null;
  error_class: BeatportErrorClass | null;
}

/** A playlist push's result, with the real playlist URL once one exists (DEC-099). */
export interface BeatportPlaylistResult {
  outcome: DiscoverRunOutcome;
  name: string;
  playlist_id: string | null;
  playlist_url: string | null;
  requested: number;
  skipped_owned: number;
  to_add: number;
  added: number;
  failed: number;
  not_attempted: number;
  failed_track_ids: number[];
  cancelled: boolean;
  error_class: BeatportErrorClass | null;
  error: string | null;
  /** True when the tracks went to a playlist that was already the user's. */
  existing_playlist: boolean;
  /** Tracks left out because the playlist already held them. */
  already_in_playlist: number;
}

/** A resolve's result (DISCOVER-04). */
export interface BeatportResolveResult {
  outcome: DiscoverRunOutcome;
  owned: number;
  to_read: number;
  up_to_date: number;
  resolved: number;
  not_found: number;
  unreadable: number;
  failed: number;
  batches: number;
  cancelled: boolean;
  error_class: BeatportErrorClass | null;
  error: string | null;
}

/** A Beatport artist a shared name is linked to, as a choice (DEC-095). */
export interface EntityLink {
  ref: string;
  beatport_id: number;
  name: string | null;
  tracks: number;
}

/** A library name whose unresolved tracks an id page gathers. */
export interface EntityLinkedName {
  name_key: string;
  name: string;
  tracks: number;
}

export interface EntityYears {
  first: number | null;
  last: number | null;
}

/** The header's facts, each the Library's own answer over the page's rules. */
export interface EntityLibrarySummary {
  tracks: number;
  years: EntityYears;
  genres: DiscoverFacet;
  related: DiscoverFacet;
  index_current: boolean;
}

/**
 * An Artist or Label page's identity and library half (DISCOVER-07). `rules`
 * go to the Library's browse unchanged. When `redirected_from` is set, a name
 * is now known by an id, and the route is replaced with `ref`.
 */
export interface EntityPage {
  kind: EntityKind;
  ref: string;
  identity: EntityIdentity;
  beatport_id: number | null;
  name_key: string | null;
  name: string | null;
  /** What to title the page: a name, else the library's commonest spelling, else "Unknown artist" (DSC-9). */
  display_name: string;
  redirected_from: string | null;
  links: EntityLink[];
  names: EntityLinkedName[];
  rules: FilterRuleSet;
  library: EntityLibrarySummary;
  /** True for a Beatport id page; a name page (shared or unlinked) cannot be followed. */
  followable: boolean;
  followed: boolean;
  /** Whether a picture is known or can still be asked for; false for a name page (DEC-318). */
  has_art: boolean;
}

export interface EntityTracksPage {
  rows: BeatportTrackRow[];
  total: number;
  tracks: number;
  owned: number;
}

/** A page's Beatport half: tracks when `ok`, otherwise the state standing in for them. */
export interface EntityBeatportHalf {
  kind: EntityKind;
  ref: string;
  state: EntityBeatportState;
  message: string;
  action: EntityAction | null;
  reason: EntityNameOnlyReason | null;
  beatport_id: number | null;
  found_by_name: boolean;
  since: string | null;
  until: string | null;
  fetched_at: string | null;
  from_cache: boolean;
  page: EntityTracksPage | null;
  resolvable: number;
  retry_after: number | null;
}

/** Who a library track credits: its artist credit, or its remixer credit. */
export type TrackCreditRole = "artist" | "remixer";

/**
 * A name a library track credits, as a link to its page (DISCOVER-11). The
 * engine splits the credit and chooses the page: the Beatport id when the
 * track is resolved and Beatport credits that name on it, the name otherwise.
 */
export interface TrackCreditLink {
  kind: EntityKind;
  name: string;
  /** `artist` or `remixer` for an artist; null for a label. */
  role: TrackCreditRole | null;
  ref: string;
  identity: EntityIdentity;
}

/** A track's artists, remixers and effective label, as links. */
export interface TrackCreditLinks {
  artists: TrackCreditLink[];
  remixers: TrackCreditLink[];
  label: TrackCreditLink | null;
}

/** The parts of the similarity rule a suggestion can score on, in the engine's order. */
export type SimilarComponent = "tempo" | "key" | "genre" | "label" | "artist";

/** One reason a suggestion scored, as the engine serializes it (DISCOVER-08). */
export type SimilarReason =
  | {
      component: "tempo";
      detail: "same" | "close" | "half" | "double";
      points: number;
      /** The seed's BPM. */
      from: number;
      /** The suggestion's BPM. */
      to: number;
    }
  | {
      component: "key";
      detail: "same" | "adjacent" | "relative";
      points: number;
      /** The seed's key, in the library's notation ("8A" or "Am"). */
      from: string;
      /** The suggestion's key. */
      to: string;
    }
  | {
      component: "genre" | "label";
      detail: "same";
      points: number;
      /** The seed's own spelling. */
      name: string;
    }
  | {
      component: "artist";
      detail: "shared";
      points: number;
      /** The shared artists, as the seed credits them. */
      names: string[];
    };

export interface SimilarTrack {
  track_id: number;
  score: number;
  reasons: SimilarReason[];
}

/** A seed's suggestions, best first; read their rows through the track-detail path. */
export interface SimilarTracks {
  seed_id: number;
  notation: SimilarKeyNotation;
  unused: SimilarComponent[];
  considered: number;
  duplicates_excluded: number;
  index_current: boolean;
  suggestions: SimilarTrack[];
}

/** How far a planned time or a target is, in whole seconds (DEC-107). */
export type SetSeconds = number;

/**
 * One thing a Set's checks found (PREP-05, DEC-106), as the engine serializes
 * it. Keys are in the library's notation; BPMs to two decimals; times in whole
 * seconds. Only a transition's warnings can be `acknowledged`.
 */
export type SetWarning =
  | {
      kind: "tempo_jump";
      /** How the next track is heard against this one, the closest way. */
      detail: "faster" | "slower";
      compared: { from: number; to: number; percent: number };
      acknowledged: boolean;
    }
  | {
      kind: "key_clash";
      detail: "no_relation";
      compared: { from: string; to: string };
      acknowledged: boolean;
    }
  | {
      kind: "tempo_unknown";
      /** Which side has no BPM: the track before, this one, or both. */
      detail: "from" | "to" | "both";
      compared: { from: number | null; to: number | null };
      acknowledged: boolean;
    }
  | {
      kind: "file_missing";
      /** A drive that was not there is not the same as a file that is gone. */
      detail: "not_found" | "drive_unavailable";
      compared: { checked_at: string | null };
      acknowledged: boolean;
    }
  | {
      kind: "file_unreadable";
      detail: "unreadable";
      compared: { checked_at: string | null };
      acknowledged: boolean;
    }
  | {
      kind: "time_outside_track";
      /** Which planned time is past the track's end. */
      detail: "out" | "in";
      compared: { length: SetSeconds; in: SetSeconds | null; out: SetSeconds | null };
      acknowledged: boolean;
    }
  | {
      kind: "over_target" | "under_target";
      /** Over is reported with untimed entries still to add; under never is. */
      detail: "all_timed" | "partly_timed";
      compared: { target: SetSeconds; planned: SetSeconds; untimed: number };
      acknowledged: boolean;
    }
  | {
      kind: "bpm_outside_range";
      detail: "below" | "above" | "both";
      compared: {
        min: number | null;
        max: number | null;
        entries: { entry_id: number; bpm: number }[];
      };
      acknowledged: boolean;
    };

/** Something worth knowing that is not a problem: a track played again (DEC-017). */
export interface SetNotice {
  kind: "repeat";
  detail: "track";
  /** The Set positions, from 0, of the track's other entries. */
  compared: { others: number[] };
}

/** What the file checks say about a Set's tracks (DEC-073, DEC-088). */
export interface SetFileCheck {
  tracks: number;
  checked: number;
  unchecked: number;
  missing: number;
  unreadable: number;
  /** No track in a non-empty Set has been checked: say so, never "none missing". */
  never_checked: boolean;
  last_checked_at: string | null;
}

/** A running time: the timed entries' sum, and how many are left out (DEC-107). */
export interface SetRunningTime {
  seconds: SetSeconds;
  timed: number;
  untimed: number;
}

/** A place on the Camelot wheel: 1 to 12, and A (minor) or B (major). */
export interface SetCamelot {
  number: number;
  letter: "A" | "B";
}

/** One entry as the lanes draw it: the values its checks read (DEC-111). */
export interface SetShapeEntry {
  entry_id: number;
  chapter_id: number;
  /** The effective tempo to two decimals; null is a gap, never a zero. */
  bpm: number | null;
  /** The effective key in the library's notation, or null. */
  key: string | null;
  camelot: SetCamelot | null;
}

/** How one transition's keys relate on the wheel. */
export interface SetShapeTransition {
  from_entry_id: number;
  to_entry_id: number;
  /** Null when the keys clash, or when either is unknown (its entry says which). */
  key_relation: SetKeyRelation | null;
}

/** A Set's tempo and key, entry by entry, in order (PREP-11). */
export interface SetShape {
  entries: SetShapeEntry[];
  transitions: SetShapeTransition[];
}

/** A Set's checks (PREP-05). Transitions and entries appear only when something was found. */
export interface SetAnalysis {
  set_id: number;
  notation: SimilarKeyNotation;
  running_time: SetRunningTime;
  /** Warnings not acknowledged, by kind; a kind with none is absent. */
  counts: Partial<Record<SetWarning["kind"], number>>;
  acknowledged: number;
  notices: Partial<Record<SetNotice["kind"], number>>;
  /** Entries with no key (DEC-201): they get no key check, and no warning. */
  without_key: number;
  files: SetFileCheck;
  transitions: { from_entry_id: number; to_entry_id: number; warnings: SetWarning[] }[];
  entries: { entry_id: number; warnings: SetWarning[]; notices: SetNotice[] }[];
  chapters: { chapter_id: number; running_time: SetRunningTime; warnings: SetWarning[] }[];
  /** The values the checks read, for the tempo and key lanes (PREP-11). */
  shape: SetShape;
}

// ---------------------------------------------------------------------------
// A Set over the wire (PREP-08)
//
// Mirrors `sets_api.py` and the models it serializes, declared in both
// processes because neither can import the other's: `desktopContract.test.ts`
// holds the two copies together, and `test_sets_contract.py` holds them to what
// the engine actually sends. Every Set method answers a `SetAnswer`: a refusal
// a person can act on keeps its code and reason across IPC.
// ---------------------------------------------------------------------------

/** The codes a Set refusal can carry; any other failure throws. */
export type SetRefusalCode =
  | "INVALID_REQUEST"
  | "SET_NOT_FOUND"
  | "SET_INSERTION_POINT_REFUSED"
  | "SET_LIST_DESTINATION_REFUSED"
  | "SET_LIST_WRITE_FAILED"
  | "LIBRARY_BUSY";

/** What a `SET_NOT_FOUND` names: gone in another window, or by a refresh. */
export type SetNotFoundReason = "set" | "chapter" | "entry";

/** Why a gap cannot be fitted as named (PREP-04); `stale` is the cue to reload. */
export type SetInsertionPointReason = "empty_set" | "no_neighbour" | "stale";

/** Why a set list cannot be saved where the dialog chose (PREP-06). */
export type SetListDestinationReason =
  | "destination_blank"
  | "destination_not_set_list"
  | "destination_is_folder"
  | "destination_folder_missing";

export interface SetRefusal {
  code: SetRefusalCode;
  message: string;
  /** Which kind of refusal, for the three codes that have more than one. */
  reason: SetNotFoundReason | SetInsertionPointReason | SetListDestinationReason | null;
  /** For a set list: the file refused, or not written. */
  path: string | null;
}

/** An answer, or the refusal standing in for it. */
export type SetAnswer<T> =
  | { value: T; refusal: null }
  | { value: null; refusal: SetRefusal };

/** A chapter as a plan reads it: its targets, its entries and how long they run. */
export interface SetChapterPlan {
  id: number;
  position: number;
  /** Empty for an unnamed chapter, drawn without a heading (DEC-103). */
  name: string;
  notes: string | null;
  target_seconds: SetSeconds | null;
  bpm_min: number | null;
  bpm_max: number | null;
  entry_ids: number[];
  running_time: SetRunningTime;
  /** When it starts, from the Set's start; null after an untimed entry. */
  starts_at: SetSeconds | null;
}

/** An entry as a plan reads it: its place, chapter, times and note (DEC-107). */
export interface SetPlannedEntry {
  entry_id: number;
  track_id: number;
  position: number;
  chapter_id: number;
  in_seconds: SetSeconds | null;
  out_seconds: SetSeconds | null;
  note: string | null;
  planned_seconds: SetSeconds | null;
  starts_at: SetSeconds | null;
  length_seconds: SetSeconds | null;
}

/** A Set's whole plan (PREP-03). */
export interface SetPlan {
  set_id: number;
  name: string;
  notes: string | null;
  chapters: SetChapterPlan[];
  entries: SetPlannedEntry[];
  running_time: SetRunningTime;
}

/** One entry of the running order, beside the Library's own row for its track. */
export interface SetEntry extends SetPlannedEntry {
  /** DEC-324: where the shown key came from, so the table can mark it (also on `track`). */
  key_source?: "yours" | "beatport" | "file" | null;
  track: LibraryTrackRow;
}

/** The whole Set in its running order, repeats included. */
export interface SetEntries {
  set_id: number;
  name: string;
  entries: SetEntry[];
  /** The most entries a Set holds (PREP-02). */
  limit: number;
}

/** Which neighbour of a gap a suggestion is fitted against. */
export type SetSuggestionSideName = "before" | "after";

/** A suggestion against one neighbour: DEC-096's score, and its reasons. */
export interface SetSuggestionSide {
  score: number;
  reasons: SimilarReason[];
}

export interface SetSuggestion {
  track_id: number;
  /** The mean of the fitted sides' scores. */
  score: number;
  /** How many times the track is already in the Set; 0 when it is not. */
  in_set: number;
  before: SetSuggestionSide | null;
  after: SetSuggestionSide | null;
  /** The Library's own row for the track (PREP-11), as an entry carries it. */
  track: LibraryTrackRow;
}

/** How two keys relate on the wheel, in the words the warnings use. */
export type SetKeyRelation = "same" | "adjacent" | "relative";

/** Why nothing fits a gap: its neighbours' tempos are too far apart. */
export interface SetNoFit {
  tempo: { from: number; to: number; gap_percent: number };
  /** Null when either key is unknown; `relation` is null when they clash. */
  key: { from: string; to: string; relation: SetKeyRelation | null } | null;
}

/** The chapter's BPM range that narrowed the pool, inclusive, open at either end. */
export interface SetBpmRange {
  chapter_id: number;
  min: number | null;
  max: number | null;
}

/** What fits at one gap of a Set, best first (PREP-04, DEC-105). */
export interface SetSuggestions {
  set_id: number;
  before_entry_id: number | null;
  after_entry_id: number | null;
  sides: SetSuggestionSideName[];
  chapter_id: number;
  bpm_range: SetBpmRange | null;
  notation: SimilarKeyNotation;
  unused: Partial<Record<SetSuggestionSideName, SimilarComponent[]>>;
  considered: number;
  duplicates_excluded: number;
  index_current: boolean;
  no_fit: SetNoFit | null;
  suggestions: SetSuggestion[];
}

/** A gap, named by the entries either side, and the Library's own pool parameters. */
export interface SetSuggestionsRequest {
  set_id: number;
  before_entry_id?: number | null;
  after_entry_id?: number | null;
  chapter_id?: number | null;
  against?: SetSuggestionSideName | null;
  limit?: number;
  q?: string;
  playlist_id?: number | null;
  filters?: FilterRuleSet | null;
  scope?: "collection" | "smart" | null;
  collection_id?: number | null;
}

/** The plain-text set list, for the clipboard (DEC-110). */
export interface SetListText {
  set_id: number;
  text: string;
}

/** What "New Set from…" copies (PREP-02): a selection in the table's order. */
export type SetSource =
  | { kind: "collection"; id: number }
  | { kind: "playlist"; id: number }
  | { kind: "selection"; track_ids: number[] };

/** A Set made, or a copy of one: the node as the tree draws it. */
export interface SetCreated {
  set: CollectionNode;
}

/** What a source was called when "New Set from…" copied it. */
export interface SetSourceUsed {
  kind: SetSource["kind"];
  id: number | null;
  name: string | null;
}

export interface SetCreatedFrom {
  set: CollectionNode;
  source: SetSourceUsed;
  /** How many entries the Set was given, repeats counted. */
  track_count: number;
}

/** A Set's notes, and when they last changed. */
export interface SetDetails {
  set_id: number;
  notes: string | null;
  updated_at: string;
}

export interface SetNotesChanged {
  details: SetDetails;
}

/** A chapter as it is stored. */
export interface SetChapter {
  id: number;
  set_id: number;
  position: number;
  name: string;
  notes: string | null;
  target_seconds: SetSeconds | null;
  bpm_min: number | null;
  bpm_max: number | null;
  created_at: string;
  updated_at: string;
}

export interface SetChapterChanged {
  chapter: SetChapter;
}

/** A chapter deleted, and the neighbour its entries joined. */
export interface SetChapterDeleted {
  deleted_chapter_id: number;
  joined: SetChapter;
}

/**
 * What PREP-10's heading dialog changes, in one write. Only the fields sent
 * change, and null clears one; `target` is typed as `m:ss` or `h:mm:ss`.
 */
export interface SetChapterUpdate {
  chapter_id: number;
  name?: string | null;
  notes?: string | null;
  target?: string | null;
  bpm_min?: number | null;
  bpm_max?: number | null;
}

/** An entry moved, and the chapter it is now in. */
export interface SetEntryMoved {
  entry: CollectionEntry;
  chapter_id: number;
}

/** An entry's chapter, planned times and note. */
export interface SetEntryPlan {
  entry_id: number;
  set_id: number;
  chapter_id: number;
  in_seconds: SetSeconds | null;
  out_seconds: SetSeconds | null;
  planned_seconds: SetSeconds | null;
  note: string | null;
}

export interface SetEntryPlanChanged {
  plan: SetEntryPlan;
}

/** The warnings between two entries, which are the only ones a person accepts. */
export type SetTransitionWarningKind = "tempo_jump" | "key_clash" | "tempo_unknown";

/** One transition's warning, named by its two entries (DEC-106). */
export interface SetTransitionWarningRef {
  from_entry_id: number;
  to_entry_id: number;
  warning: SetTransitionWarningKind;
}

/** A warning accepted, with the values it accepted: it lapses when they change. */
export interface SetAcknowledgement {
  id: number;
  set_id: number;
  from_entry_id: number;
  to_entry_id: number;
  warning: SetTransitionWarningKind;
  compared: Record<string, unknown>;
  created_at: string;
}

export interface SetAcknowledged {
  acknowledgement: SetAcknowledgement;
}

export interface SetUnacknowledged {
  /** False when there was nothing to withdraw. */
  removed: boolean;
}

/** The three forms a set list is saved in, named by the file's extension. */
export type SetListFormat = "text" | "csv" | "m3u8";

/** What a set list save wrote. */
export interface SetListSaved {
  set_id: number;
  /** The file written, absolute. */
  path: string;
  format: SetListFormat;
  entries: number;
  missing_files: number;
  untimed: number;
  bytes_written: number;
}

export interface SetListSave {
  saved: SetListSaved;
}

/** What the set list save dialog is opened with. */
export interface SetListDialogRequest {
  /** The Set's name, which the suggested file is named after. */
  setName: string;
  /** A file chosen before, to reopen at after a refusal. */
  currentPath?: string | null;
}

/** What the set list save dialog answers: a file, or that none was chosen. */
export type SetListDestinationChoice =
  | { canceled: true }
  | { canceled: false; filePath: string };

/** A run's request; anything left out takes the engine's default. */
export interface DiscoverRunRequest {
  genre_ids?: number[];
  charts_from?: string;
  charts_to?: string;
  new_releases_days?: number;
  /** The release window, both or neither; takes the place of new_releases_days. */
  releases_from?: string;
  releases_to?: string;
  /** Library artist names; absent or null is the whole library, [] is none. */
  artists?: string[] | null;
  labels?: string[] | null;
  /** With no artist chosen, also read charts by regular Beatport users; absent is false. */
  include_user_charts?: boolean;
}

/** A push: explicit ids, or a run and the order and filter its table shows. */
export type BeatportPlaylistRequest = {
  name?: string | null;
  include_owned?: boolean;
  /** An existing playlist of the user's to add to, instead of making a new one. */
  playlist_id?: string | null;
} & (
  | { track_ids: number[] }
  | { run_id: number; owned?: DiscoverOwnedFilter; sort?: DiscoverRunSort; dir?: DiscoverSortDirection }
  | { run_id: number; groups: DiscoverGroupRef[] }
);

/** Similar Tracks' seed and the Library's own scope parameters (DISCOVER-08). */
export interface SimilarTracksRequest {
  track_id: number;
  limit?: number;
  q?: string;
  playlist_id?: number | null;
  filters?: FilterRuleSet | null;
  scope?: "collection" | "smart" | null;
  collection_id?: number | null;
}

/**
 * A Set's methods (PREP-08), on `window.cuepoint.sets`. Each answers its value
 * or the refusal standing in for it. Adding and removing entries stays on the
 * Collection methods (PREP-02).
 */
/**
 * The waveform analysis (WAVE-03).
 *
 * Mirrors `waveforms_api.py` and `AnalysisStatus.to_dict`, and
 * `engineClient.ts`'s copy of both; `desktopContract.test.ts` holds the three
 * together. WAVE-05 adds the waveforms themselves.
 */
export type WaveformAnalysisState = "running" | "paused" | "idle" | "unavailable";

export interface WaveformAnalysisStatus {
  state: WaveformAnalysisState;
  /** The persisted setting; a requested track is still analysed while it is set. */
  paused: boolean;
  /** The running job, followed on the status strip. */
  job_id: string | null;
  /** Tracks whose file the last check found present. */
  present: number;
  /** Of those, tracks with a waveform for the file as it is. */
  analysed: number;
  /** Of those, tracks whose file could not be read; not retried until it changes. */
  failed: number;
  /** Present tracks with neither. */
  remaining: number;
  /** Files an hour over the last ten minutes, while a run goes and there is enough to say. */
  rate_per_hour: number | null;
  eta_seconds: number | null;
  /** Why it is unavailable: `decoder_missing`. */
  reason: string | null;
  /** What the waveform data takes on disk; "Delete waveform data" says it first. */
  store_bytes: number;
}

/** The codes a waveform refusal can carry; any other failure throws. */
export type WaveformRefusalCode =
  | "INVALID_REQUEST"
  | "WAVEFORMS_SETTING_FAILED"
  | "WAVEFORMS_STORE_FAILED";

export interface WaveformRefusal {
  code: WaveformRefusalCode;
  message: string;
}

/** An answer, or the refusal standing in for it. */
export type WaveformAnswer<T> =
  | { value: T; refusal: null }
  | { value: null; refusal: WaveformRefusal };

/**
 * A track's waveform state: a picture, or why there is none (WAVE-02).
 * `paused` is not among them: it is the analysis's, and travels beside.
 */
export type WaveformTrackState =
  | "ready"
  | "failed"
  | "missing"
  | "unchecked"
  | "waiting"
  | "unavailable";

/** One beat grid marker, as Rekordbox wrote it (WAVE-04). */
export interface BeatGridMarker {
  start_ms: number;
  bpm: number;
  /** The time signature as written, such as `4/4`. */
  meter: string | null;
  /** Which beat of the bar the marker is, 1–4. */
  beat: number | null;
}

/** A track's marks as a drawing needs them: every cue, and every grid marker. */
export interface WaveformMarks {
  /** Whether the library's marks have been read at all. */
  read: boolean;
  cues: TrackCue[];
  grid: BeatGridMarker[];
}

/** Why a measured track has no loudness value (WAVE-08). */
export type WaveformLoudnessReason = "too_quiet" | "silent" | "not_measured";

/**
 * A track's loudness, measured with its waveform (WAVE-08, DEC-124): shown,
 * never applied. A value with its peak, or a reason; a track too quiet to
 * measure may still have a peak.
 */
export interface WaveformLoudness {
  /** The whole track's integrated loudness, in LUFS, to 0.1. */
  integrated_lufs: number | null;
  /** Its highest sample, in dBFS, to 0.1. */
  peak_dbfs: number | null;
  reason: WaveformLoudnessReason | null;
}

/** One track's answer from `waveforms.get`. */
export interface WaveformTrack {
  track_id: number;
  state: WaveformTrackState;
  /** Why it failed, or why it is missing. */
  reason: string | null;
  /** A ready waveform's own length. */
  duration_ms: number | null;
  /** A ready waveform's loudness; null while it is still to be measured. */
  loudness: WaveformLoudness | null;
  /**
   * A ready waveform at the width asked: `width × 4` bytes, each column's full,
   * low, mid and high band, 0–255. Decoded from the engine's base64 in main, so
   * the renderer never parses a string. Null unless ready.
   */
  data: Uint8Array | null;
  /** The track's cues and grid, when asked for; null otherwise. */
  marks: WaveformMarks | null;
}

/**
 * What `waveforms.get` asks for: each track's picture at a width, or with
 * `data: false` its state and loudness alone, without reading a picture or
 * taking a width (WAVE-08).
 */
export type WaveformsQuery = {
  track_ids: number[];
  marks?: boolean;
} & ({ width: number; data?: true } | { width?: undefined; data: false });

/** A batch of waveforms at one width (`GET /api/v1/waveforms`). */
export interface WaveformBatch {
  /** The width asked for; null for a batch asked without pictures (`data: false`). */
  width: number | null;
  /** The analysis's pause: a `waiting` track waits for a paused analysis. */
  paused: boolean;
  /** In the order asked, each once; ids that are no track are left out. */
  waveforms: WaveformTrack[];
  /** Ids asked for that are no track, so a caller stops asking. */
  unknown: number[];
}

/** What a request queued (`POST /api/v1/waveforms/request`). */
export interface WaveformsRequested {
  requested: number[];
  /** The job analysing them, or null when nothing can (no decoder). */
  job_id: string | null;
}

/**
 * A track's zoomed waveform state (T4): the overview's states, and `working`
 * while the engine decodes it for the player.
 */
export type WaveformDetailState = WaveformTrackState | "working";

/**
 * One track's zoomed waveform (T4): `columns × 4` bytes at `rate_hz` columns a
 * second, each column's full, low, mid and high band, 0-255. Decoded from the
 * engine's base64 in main. Everything but the state is null unless ready.
 */
export interface WaveformDetail {
  track_id: number;
  state: WaveformDetailState;
  reason: string | null;
  rate_hz: number | null;
  duration_ms: number | null;
  columns: number | null;
  data: Uint8Array | null;
}

/** What `waveforms.requestDetail` answers: the state after the request. */
export interface WaveformDetailRequested {
  track_id: number;
  state: WaveformDetailState;
}

/** What "Delete waveform data" deleted. */
export interface WaveformDataDeleted {
  waveforms: number;
  freed_bytes: number;
}

/** "Delete waveform data"'s answer: what went, and the analysis after. */
export interface WaveformDataDeletion {
  deleted: WaveformDataDeleted;
  analysis: WaveformAnalysisStatus;
}

/** `window.cuepoint.waveforms`: every method answers `{ value, refusal }`. */
export interface WaveformsBridge {
  /** The analysis as a whole: its state, counts and rate. */
  analysis: () => Promise<WaveformAnswer<WaveformAnalysisStatus>>;
  /** Pause, persisted across a restart, and stop a running run. */
  pause: () => Promise<WaveformAnswer<WaveformAnalysisStatus>>;
  /** Clear the pause and start a run. */
  resume: () => Promise<WaveformAnswer<WaveformAnalysisStatus>>;
  /**
   * At most 200 tracks' states, loudness and pictures at a width of 16–1,200;
   * with `marks`, their cues and grid; with `data: false`, no pictures.
   */
  get: (params: WaveformsQuery) => Promise<WaveformAnswer<WaveformBatch>>;
  /** One track's zoomed waveform, or why there is none yet (T4). */
  detail: (params: { track_id: number }) => Promise<WaveformAnswer<WaveformDetail>>;
  /**
   * Ask for a track's zoomed waveform to be made, ahead of the queue. With
   * `low`, a prepare-ahead request: it never displaces a wanted one, is turned
   * away (state stays `waiting`) while the engine is busy, and yields to a
   * wanted request for another track.
   */
  requestDetail: (params: { track_id: number; low?: boolean }) => Promise<WaveformAnswer<WaveformDetailRequested>>;
  /** Analyse these tracks first, at most 50, even while paused. */
  request: (params: { track_ids: number[] }) => Promise<WaveformAnswer<WaveformsRequested>>;
  /** Empty the waveform data; the analysis starts again unless paused. */
  deleteData: () => Promise<WaveformAnswer<WaveformDataDeletion>>;
}

export interface SetsBridge {
  plan: (params: { set_id: number }) => Promise<SetAnswer<SetPlan>>;
  entries: (params: { set_id: number }) => Promise<SetAnswer<SetEntries>>;
  analysis: (params: { set_id: number }) => Promise<SetAnswer<SetAnalysis>>;
  suggestions: (params: SetSuggestionsRequest) => Promise<SetAnswer<SetSuggestions>>;
  setListText: (params: { set_id: number }) => Promise<SetAnswer<SetListText>>;
  create: (params: { name: string; parent_id?: number | null }) => Promise<SetAnswer<SetCreated>>;
  createFrom: (params: { source: SetSource; name?: string | null; parent_id?: number | null }) => Promise<SetAnswer<SetCreatedFrom>>;
  duplicate: (params: { set_id: number; name?: string | null }) => Promise<SetAnswer<SetCreated>>;
  setNotes: (params: { set_id: number; notes: string | null }) => Promise<SetAnswer<SetNotesChanged>>;
  createChapter: (params: {
    set_id: number;
    name?: string;
    position?: number | null;
    after_chapter_id?: number | null;
  }) => Promise<SetAnswer<SetChapterChanged>>;
  updateChapter: (params: SetChapterUpdate) => Promise<SetAnswer<SetChapterChanged>>;
  moveChapter: (params: { chapter_id: number; position: number }) => Promise<SetAnswer<SetChapterChanged>>;
  deleteChapter: (params: { chapter_id: number }) => Promise<SetAnswer<SetChapterDeleted>>;
  splitChapter: (params: { entry_id: number; name?: string }) => Promise<SetAnswer<SetChapterChanged>>;
  moveEntry: (params: { entry_id: number; position: number; chapter_id?: number | null }) => Promise<SetAnswer<SetEntryMoved>>;
  setEntryTimes: (params: { entry_id: number; in_time: string | null; out_time: string | null }) => Promise<SetAnswer<SetEntryPlanChanged>>;
  setEntryNote: (params: { entry_id: number; note: string | null }) => Promise<SetAnswer<SetEntryPlanChanged>>;
  acknowledge: (params: SetTransitionWarningRef) => Promise<SetAnswer<SetAcknowledged>>;
  unacknowledge: (params: SetTransitionWarningRef) => Promise<SetAnswer<SetUnacknowledged>>;
  saveSetList: (params: { set_id: number; destination_path: string }) => Promise<SetAnswer<SetListSave>>;
  /** Where to save a set list: the dialog only chooses, the engine judges. */
  chooseSetListDestination: (request: SetListDialogRequest) => Promise<SetListDestinationChoice>;
}

/**
 * What an engine error says about itself (REPORT-04, DEC-126): the HTTP status
 * (below 500 is a refusal), the code, and the engine's own report of a 500.
 * Each is null when the error did not come from the engine, or had none.
 */
export interface BridgeErrorFields {
  status: number | null;
  code: string | null;
  reportId: string | null;
}

/**
 * A rejection from the bridge, as the preload builds it. `message` is the
 * engine's words, as it always was. The fields are properties on the preload's
 * side; `contextBridge` rebuilds an Error from its message alone, so a page
 * reads them through `bridgeErrorFields` (`./bridgeError.ts`).
 */
export interface BridgeError extends Error, BridgeErrorFields {}

/**
 * The updater (DIST-06). Mirrors `UpdateState` in `electron/updater.ts`.
 *
 * The phase text's `available` is folded into the states that show it:
 * `downloading` where an update downloads by itself (Windows, Mac) and `manual`
 * where the person has to fetch it (Linux, DEC-174; a Mac whose app cannot be
 * replaced, DEC-170).
 */
export type UpdateStatus = "idle" | "checking" | "up-to-date" | "downloading" | "ready" | "manual" | "failed";

export interface UpdateState {
  status: UpdateStatus;
  /** The running version. */
  currentVersion: string;
  /** The version found, once there is one. */
  version: string | null;
  /** The release's notes, as Markdown. */
  notes: string | null;
  /** 0 to 100 while downloading (100 once ready); null otherwise. */
  progress: number | null;
  /** The release's page on GitHub; open it with `openReleasePage`. */
  releaseUrl: string | null;
  /** Why the person must fetch the update themselves; set with `manual`. */
  manualReason: "linux" | "cannot-replace" | "needs-newer-macos" | null;
  /** Set with `failed`. `could-not-check` is offline, rate limited or timed out and is not an error report. */
  error: "could-not-check" | "download-failed" | "install-failed" | null;
  /** When a check last finished, as an ISO date; null before the first. */
  lastCheckedAt: string | null;
}

/** The running version's release notes (DEC-172). */
export interface WhatsNew {
  version: string;
  /** Markdown, or null when none could be found. */
  notes: string | null;
  releaseUrl: string | null;
}

/** One backup of the library (HARDEN-01). `reason` is launch, manual, pre-upgrade, pre-restore or pre-restore-damaged. */
export interface BackupEntry {
  name: string;
  createdAt: string;
  reason: string;
  appVersion: string | null;
  bytes: number;
  fromVersion?: string | null;
  toVersion?: string | null;
}

export interface BackupList {
  backups: BackupEntry[];
  /** Where the backups are kept; null when it cannot be said. */
  folder: string | null;
}

export interface BackupRunningWork {
  id: string;
  type: string;
  state: string;
}

/** A restore never rejects for a refusal: `WORK_RUNNING` names the work, `RESTORE_IN_PROGRESS` means one is going on. */
export type BackupRestoreResult =
  | { ok: true; safetyBackup?: string; engineRunning: boolean }
  | { ok: false; errorCode: string; message: string; running?: BackupRunningWork[] };

/** What a restore pushes as it goes; `restored` is the cue to reload every view. */
export type BackupRestoreEvent =
  | { phase: "stopping" | "restoring" | "starting" }
  | { phase: "restored"; safetyBackup?: string }
  | { phase: "failed"; errorCode: string; message: string };

export interface BackupsBridge {
  list: () => Promise<BackupList>;
  /** Back up now (reason `manual`). */
  create: () => Promise<BackupEntry>;
  /**
   * Restore a backup: main stops CuePoint's work, restores, and starts it again, whatever the
   * outcome. With work running and no `cancelRunning`, nothing is touched and the answer is
   * `WORK_RUNNING`; asking first (DEC-173) is the page's job. `cancelRunning` cancels the work
   * through its own cancel and waits for it.
   */
  restore: (name: string, options?: { cancelRunning?: boolean }) => Promise<BackupRestoreResult>;
  /** Show the backups folder, or one backup in it; false when the folder is not known. */
  showInFolder: (name?: string) => Promise<boolean>;
  onRestoreEvent: (listener: (event: BackupRestoreEvent) => void) => () => void;
}

/** What the engine worked the library out to be at start (HARDEN-03). */
export type LibraryStateName = "ok" | "damaged" | "too_new" | "upgrade_failed" | "needs_space" | "upgrading";

/** A backup the library state names as a way back. */
export interface LibraryWayBack {
  name: string;
  createdAt: string;
  reason: string;
}

/** The library's state and the way back from it (HARDEN-03), as `/api/v1/status` carries it. */
export interface LibraryStatus {
  state: LibraryStateName;
  appVersion: string;
  /** The version that last opened the library; null when it cannot be told. */
  libraryVersion: string | null;
  schemaVersion: number | null;
  headVersion: number | null;
  /** The newest backup that passes `quick_check`; null when none does (yet). */
  newestGoodBackup: LibraryWayBack | null;
  preUpgradeBackup: LibraryWayBack | null;
  /** With `needs_space`: about how many free bytes the update needs. */
  requiredFreeBytes: number | null;
  failedMigration: string | null;
  /** The last session did not end properly (main's own answer). */
  uncleanExit: boolean;
  computedAt: string;
  integrityCheck: { state: "idle" | "running" | "ok" | "failed"; finishedAt: string | null };
  /** Set when the launch backup was skipped (no room); null otherwise. */
  launchBackupSkipped: { reason?: string } | null;
}

export interface LibraryBridge {
  getState: () => Promise<LibraryStatus>;
  /** Whether the last session did not end properly; answers even when the engine is not up. */
  getUncleanExit: () => Promise<boolean>;
  /** "Try again": the engine works the state out again. Answers at once; `onStateChanged` says when it has. */
  recheck: () => Promise<void>;
  /** Called when the state may have changed (a check failed, a recheck settled). Returns an unsubscribe. */
  onStateChanged: (listener: () => void) => () => void;
}

/** A window that was reloaded after it stopped (HARDEN-05). */
export interface WindowRecoveryBridge {
  /** The message to show, once: "CuePoint's window stopped and was reopened."; null when there is none. */
  take: () => Promise<string | null>;
  /** Called with the message when the reloaded page is listening. Returns an unsubscribe. */
  onReopened: (listener: (message: string) => void) => () => void;
}

export interface UpdatesBridge {
  getState: () => Promise<UpdateState>;
  /** Check now; a check that is running is joined. Answers the state it ends in. */
  check: () => Promise<UpdateState>;
  /**
   * Restart now: quit, install and reopen. Only when `status` is `ready`; answers whether it started.
   * Asking first while work runs (DEC-173) is the page's job.
   */
  restart: () => Promise<boolean>;
  /** Every change of state, and the current one at once; returns the function that stops listening. */
  subscribe: (listener: (state: UpdateState) => void) => () => void;
  /** After an update, the new version's notes, once; null on a first install or when already seen. */
  getWhatsNew: () => Promise<WhatsNew | null>;
  dismissWhatsNew: () => Promise<void>;
  /** The running version's notes, for Settings' "What's new" link. */
  getNotes: () => Promise<WhatsNew>;
  /**
   * Open a release page in the browser: the found update's (`update`, the default), the running
   * version's (`current`), or after an install that did not take, that version's installer for this
   * computer (`installer`; its release page when there is none). The address is main's own and is
   * never one the page sends. Answers whether it opened.
   */
  openReleasePage: (which?: "update" | "current" | "installer") => Promise<boolean>;
  /**
   * Open a link from a release's notes in the browser. Main opens it only over https, on GitHub or
   * CuePoint's own site, and refuses anything else quietly. Answers whether it opened.
   */
  openLink: (url: string) => Promise<boolean>;
}

export interface CuePointBridge {
  /**
   * The fields of an engine error the page caught, found by its message (REPORT-04).
   * Null for any other error. Prefer `bridgeErrorFields`, which asks this only when the
   * error itself has none. Absent in a browser tab, or in an older shell.
   */
  engineErrorFields?: (message: string) => BridgeErrorFields | null;
  getEngineStatus: () => Promise<EngineStatus>;
  /** Absent when running in a browser tab, or in an older shell. */
  player?: PlayerBridge;
  /** A Set's reads and edits (PREP-08). Absent in a browser tab, or in an older shell. */
  sets?: SetsBridge;
  /** The waveform analysis (WAVE-03). Absent in a browser tab, or in an older shell. */
  waveforms?: WaveformsBridge;
  restartEngine?: () => Promise<EngineStatus>;
  /**
   * Called each time main says the engine's status may have changed (an exit, a restart,
   * healthy again); the page then re-reads `getEngineStatus()`. Returns an unsubscribe.
   * Absent in a browser tab, or in an older shell.
   */
  onEngineStatusChanged?: (listener: () => void) => () => void;
  getJob: (jobId: string) => Promise<JobStatus>;
  getJobResults: (jobId: string) => Promise<JobResultsResponse>;
  /**
   * Ask a running job to stop — any job, not only a match (ORG-13).
   *
   * One store, one cancel, and every job type checks it. Work already applied
   * stays applied and the job says how far it got (DEC-063).
   */
  cancelJob: (jobId: string) => Promise<{ id: string; state: string }>;
  getBeatportTokenStatus: () => Promise<BeatportTokenStatus>;
  setBeatportToken: (token: string) => Promise<BeatportTokenStatus>;
  testBeatportToken: (body?: { token?: string }) => Promise<BeatportTokenTestResult>;
  /** Open the Beatport sign-in window; resolves with the state once it is signed in or closed. */
  beatportSignIn: () => Promise<BeatportAuth>;
  /** Forget the sign-in everywhere: stored token, the window's cookies and the engine's copy. */
  beatportSignOut: () => Promise<BeatportAuth>;
  getBeatportAuth: () => Promise<BeatportAuth>;
  /** Hand a pasted token to main to keep; the answer is a status, not the token. */
  saveBeatportPastedToken: (token: string) => Promise<BeatportAuth>;
  /** Called with every change of the sign-in; returns the unsubscribe. */
  onBeatportAuthChanged: (listener: (auth: BeatportAuth) => void) => () => void;
  getRecentActivity?: (params?: {
    limit?: number;
    type?: string;
  }) => Promise<ActivityFeed>;
  listJobs?: (params?: {
    state?: "active" | "all";
    limit?: number;
  }) => Promise<EngineJobList>;
  searchLibrary?: (params: {
    q: string;
    limit?: number;
    offset?: number;
  }) => Promise<LibrarySearchResponse>;
  browseLibrary?: (params: LibraryBrowseParams) => Promise<LibrarySearchResponse>;
  getLibraryPlaylists?: () => Promise<LibraryPlaylistTree>;
  getLibraryFacet?: (params: {
    field: string;
    q?: string;
    playlistId?: number | null;
    filters?: FilterRuleSet | null;
    limit?: number;
    /**
     * CuePoint's own scope (ORG-08, used by ORG-12). A tag list inside a
     * Collection offers the tags that Collection's tracks carry; the library's
     * would offer one that empties the table the moment it is chosen.
     */
    scope?: "collection" | "smart";
    collectionId?: number | null;
  }) => Promise<LibraryFacet>;
  /** The Key, BPM and Genre quick filters for a view (FLW-4). */
  getLibraryQuickFacets?: (params: {
    q?: string;
    playlistId?: number | null;
    filters?: FilterRuleSet | null;
    scope?: "collection" | "smart";
    collectionId?: number | null;
  }) => Promise<LibraryQuickFacets>;
  /** The keys that mix with a key, by the engine's rule (PAGES-10). */
  getCompatibleKeys?: (params: { key: string }) => Promise<CompatibleKeys>;
  /** The keys of chosen sources, counted once per track (PAGES-16). */
  getKeysPopulation?: (params: { sources: KeySource[] }) => Promise<KeysPopulation>;
  getLibraryFilterFields?: () => Promise<LibraryFilterVocabulary>;
  getLibraryTrack?: (params: { trackId: number }) => Promise<LibraryTrackDetail>;
  /**
   * A track's artwork thumbnail as an object URL, or null when it has none
   * (CLEAN-09). The file's own picture first, then Beatport's for an accepted
   * match. The URL holds the image in memory until `releaseTrackArtwork` is
   * called with it.
   */
  getTrackArtwork?: (params: {
    trackId: number;
    size: ArtworkSize;
  }) => Promise<string | null>;
  releaseTrackArtwork?: (url: string) => void;
  // CuePoint's own organization (ORG-08). Optional like every method added
  // after the bridge existed: the renderer runs in a browser tab too, and an
  // older shell exposes none of these.
  getCollections?: () => Promise<CollectionTree>;
  getCollectionEntries?: (params: {
    collectionId: number;
    limit?: number;
    offset?: number;
  }) => Promise<CollectionEntryPage>;
  createCollection?: (params: {
    kind: "folder" | "collection";
    name: string;
    parent_id?: number | null;
  }) => Promise<{ collection: CollectionNode }>;
  /** A plain Collection holding these tracks in order, made atomically (STATS-05). */
  createCollectionFrom?: (params: {
    name: string;
    parent_id?: number | null;
    track_ids: number[];
  }) => Promise<{ collection: CollectionNode }>;
  renameCollection?: (params: {
    id: number;
    name: string;
  }) => Promise<{ collection: CollectionNode }>;
  moveCollection?: (params: {
    id: number;
    parent_id?: number | null;
    position?: number | null;
  }) => Promise<{ collection: CollectionNode }>;
  deleteCollection?: (params: { id: number }) => Promise<{ removed: CollectionSubtree }>;
  previewCollectionDelete?: (params: {
    id: number;
  }) => Promise<{ removes: CollectionSubtree }>;
  addTracksToCollection?: (params: {
    collection_id: number;
    track_ids: number[];
  }) => Promise<CollectionAdded>;
  insertTrackInCollection?: (params: {
    collection_id: number;
    track_id: number;
    position: number;
    /** In a Set, the chapter for a place on a boundary (PREP-08). */
    chapter_id?: number | null;
  }) => Promise<{ entry: CollectionEntry }>;
  removeCollectionEntries?: (params: {
    entry_ids: number[];
  }) => Promise<{ removed: number }>;
  reorderCollectionEntry?: (params: {
    entry_id: number;
    position: number;
  }) => Promise<{ entry: CollectionEntry }>;
  saveSmartCollection?: (params: {
    name: string;
    rules: FilterRuleSet;
    parent_id?: number | null;
    sort?: string | null;
    dir?: "asc" | "desc" | null;
  }) => Promise<{ collection: CollectionNode }>;
  updateSmartCollection?: (params: {
    id: number;
    rules: FilterRuleSet;
    sort?: string | null;
    dir?: "asc" | "desc" | null;
  }) => Promise<{ collection: CollectionNode }>;
  duplicateSmartCollection?: (params: {
    id: number;
    name?: string | null;
  }) => Promise<{ collection: CollectionNode }>;
  freezeSmartCollection?: (params: {
    id: number;
    name?: string | null;
  }) => Promise<FrozenCollection>;
  getTags?: () => Promise<TagVocabulary>;
  createTag?: (params: {
    name: string;
    category?: string | null;
    colour?: string | null;
  }) => Promise<{ tag: Tag }>;
  updateTag?: (params: {
    id: number;
    name?: string;
    category?: string | null;
    colour?: string | null;
  }) => Promise<{ tag: Tag }>;
  deleteTag?: (params: { id: number }) => Promise<{ untagged: number }>;
  mergeTags?: (params: {
    source_id: number;
    target_id: number;
  }) => Promise<{ moved: number }>;
  assignTag?: (params: {
    tag_id: number;
    track_ids: number[];
  }) => Promise<{ changed: number; track_ids: number[] }>;
  unassignTag?: (params: {
    tag_id: number;
    track_ids: number[];
  }) => Promise<{ changed: number; track_ids: number[] }>;
  setTrackMetadata?: (params: {
    trackId: number;
    rating?: number | null;
    favorite?: boolean;
    notes?: string | null;
  }) => Promise<{ metadata: TrackMetadata }>;
  getTrackHistory?: (params: {
    trackId: number;
    limit?: number;
  }) => Promise<TrackHistory>;
  applyBatch?: (params: {
    selection: BatchSelection;
    operation: BatchOperation;
  }) => Promise<BatchOutcome>;
  // Clean (CLEAN-11). Optional, like every method added after the bridge
  // existed. What a state, a hand edit or a tag write may be is the engine's.
  startCleanMatch?: (params: {
    selection: BatchSelection;
    rematch?: boolean;
    label?: string;
  }) => Promise<MatchStarted>;
  resumeCleanMatch?: (params: { job_id: string }) => Promise<MatchStarted>;
  getResumableMatches?: () => Promise<ResumableMatches>;
  getTrackMatches?: (params: { trackId: number }) => Promise<TrackMatches>;
  getMatchCandidates?: (params: { attemptId: number }) => Promise<AttemptCandidates>;
  getTrackFolder?: (params: { trackId: number }) => Promise<TrackFolder>;
  decideMatch?: (params: {
    decision: "accept" | "reject" | "clear";
    track_id?: number;
    candidate_id?: number;
    selection?: BatchSelection;
  }) => Promise<DecisionOutcome>;
  applyMatch?: (params: {
    fields: OverrideField[];
    track_id?: number;
    selection?: BatchSelection;
  }) => Promise<ApplyOutcome>;
  /** What applying would change, in tracks and per field, without applying it. */
  previewApplyMatch?: (params: {
    fields: OverrideField[];
    selection: BatchSelection;
  }) => Promise<{ tracks: number; fields: Partial<Record<OverrideField, number>> }>;
  /** Accept a candidate and copy the ticked fields as one act (C14). */
  correctMatch?: (params: {
    track_id: number;
    candidate_id: number;
    fields: CorrectField[];
    replace_key?: boolean;
  }) => Promise<CorrectOutcome>;
  /** The same for a selection: each track's proposal. Inline or as a job. */
  correctMatches?: (params: {
    selection: BatchSelection;
    fields: CorrectField[];
    replace_key?: boolean;
  }) => Promise<CorrectBatchOutcome>;
  /** Past searches, newest first (C14). */
  getMatchJobs?: (params?: {
    q?: string;
    limit?: number;
    offset?: number;
  }) => Promise<MatchJobs>;
  /**
   * Forget past matches (I3): each run's rows and review list, with the resumes that finished it.
   * No track loses its match, its corrections or what was decided. Refused with MATCH_RUNNING while
   * a run is still going. `deleted` counts the ids that named a run.
   */
  deleteMatchJobs?: (params: { job_ids: string[] }) => Promise<{ deleted: number }>;
  /** Every track of a run, or of a playlist, with where each stands and whether it is ticked (the Review table). */
  getMatchReview?: (params?: {
    jobId?: string;
    playlistId?: number;
    /** The `cursor` of the last row read: read on from it. */
    after?: string;
    limit?: number;
    /** Answer only the ids of the ticked tracks, which Sync takes to the files. */
    tickedIds?: boolean;
    /** `score`: the lowest Match % first, no match last; `list`: the run's own order (the default). A cursor belongs to its order. */
    order?: "list" | "score";
  }) => Promise<MatchReview>;
  /** Tick or untick tracks of a review (named, or a whole review by its scope): whether their Beatport values are synced. */
  setMatchTicks?: (params: {
    ticked: boolean;
    track_ids?: number[];
    scope?: MatchTickScope;
  }) => Promise<MatchTicksOutcome>;
  /** A candidate's Beatport artwork as an object URL, or null; release with `releaseTrackArtwork`. */
  getCandidateArtwork?: (params: {
    candidateId: number;
    size: ArtworkSize;
  }) => Promise<string | null>;
  /** A candidate's audio preview as an object URL, or null; release with `releaseCandidatePreview`. */
  getCandidatePreview?: (params: { candidateId: number }) => Promise<string | null>;
  releaseCandidatePreview?: (url: string) => void;
  /**
   * A Beatport track's 2-minute sample as an object URL, or null when it has
   * none or Beatport is unreachable (DEC-269). Release it with
   * `releaseCandidatePreview`, which revokes any blob URL.
   */
  getCatalogPreview?: (params: { beatportTrackId: number }) => Promise<string | null>;
  setTrackOverrides?: (params: {
    trackId: number;
    key?: string | null;
    bpm?: number | null;
    genre?: string | null;
    label?: string | null;
    year?: number | null;
  }) => Promise<{ track: LibraryTrackRow }>;
  revertChange?: (params: { change_id: number }) => Promise<{ revert: FieldRevert }>;
  /** Revert a batch, or with `track_id` only that track's part of it (Undo on one row after Accept all). */
  revertBatch?: (params: { batch_id: string; track_id?: number }) => Promise<BatchRevertOutcome>;
  /** Search Beatport for a track with words of one's own; the results are scored and stored as an attempt. */
  searchMatch?: (params: { track_id: number; query: string }) => Promise<MatchSearchAnswer>;
  startFileCheck?: (params: { selection: BatchSelection }) => Promise<FileCheckStarted>;
  /** Opens the native folder picker, then looks there for the selection's missing files. The renderer names no path. */
  startFileFind?: (params: { selection: BatchSelection }) => Promise<FileFindStarted>;
  startDuplicateScan?: (params?: {
    signals?: DuplicateSignal[];
  }) => Promise<DuplicateScanStarted>;
  getDuplicateGroups?: (params?: {
    signal?: DuplicateSignal;
    includeDismissed?: boolean;
    limit?: number;
    offset?: number;
  }) => Promise<DuplicateGroupList>;
  dismissDuplicateGroup?: (params: { group_id: number }) => Promise<{ group: DuplicateGroup }>;
  restoreDuplicateGroup?: (params: { group_id: number }) => Promise<{ group: DuplicateGroup }>;
  keepDuplicateTrack?: (params: { group_id: number; track_id: number }) => Promise<DuplicateKept>;
  getLibraryPending?: () => Promise<LibraryPending>;
  startArtworkScan?: (params: {
    selection: BatchSelection;
    fetch_beatport?: boolean;
  }) => Promise<ArtworkScanStarted>;
  previewTagWrite?: (params: {
    selection: BatchSelection;
    options?: TagWriteOptions;
  }) => Promise<TagPreviewOutcome>;
  startTagWrite?: (params: {
    preview_id: string;
    options?: TagWriteOptions;
  }) => Promise<TagWriteStarted>;
  countTagPreview?: (params: {
    preview_id: string;
    options: TagWriteOptions;
  }) => Promise<TagCountOutcome>;
  /** What a Sync would change in the files: the match's values laid over the tracks' own, in memory; writes nothing. */
  previewSync?: (params: {
    selection: BatchSelection;
    options?: TagWriteOptions;
  }) => Promise<TagPreviewOutcome>;
  /** Sync a kept preview: one job writes the files, then records the decisions and the values each file got. */
  startSync?: (params: {
    preview_id: string;
    options?: TagWriteOptions;
  }) => Promise<TagWriteStarted>;
  getCleanPlaylists?: () => Promise<CleanPlaylists>;
  startTagRestore?: (params: {
    job_id?: string;
    track_id?: number;
  }) => Promise<TagRestoreStarted>;
  getTagWrites?: (params: {
    jobId?: string;
    trackId?: number;
    limit?: number;
    offset?: number;
  }) => Promise<TagWriteRecord>;
  getLibraryHealth?: () => Promise<LibraryHealth>;
  /** The Statistics page's plays, spreads and health over a scope (STATS-04). */
  getStatisticsPlays?: (params?: StatisticsPlaysParams) => Promise<StatisticsPlays>;
  getStatisticsSpreads?: (params?: { scope?: StatisticsScope }) => Promise<StatisticsSpreads>;
  getStatisticsHealth?: (params?: { scope?: StatisticsScope }) => Promise<StatisticsHealth>;
  exportReviewList?: (params: {
    selection: BatchSelection;
    format: ReviewExportFormat;
    file_path: string;
    overwrite?: boolean;
  }) => Promise<ReviewExportResult>;
  /** What a Rekordbox export would write; a refusal is an answer, not a throw. */
  previewRekordboxExport?: (params: {
    collection_ids?: number[] | null;
    key_format?: RekordboxKeyFormat | null;
  }) => Promise<RekordboxExportPreviewAnswer>;
  /** Start one, to a file `chooseRekordboxExportDestination` returned. */
  startRekordboxExport?: (params: {
    collection_ids?: number[] | null;
    key_format?: RekordboxKeyFormat | null;
    destination_path: string;
  }) => Promise<RekordboxExportStartAnswer>;
  getRekordboxExportHistory?: (params?: { limit?: number }) => Promise<RekordboxExportHistory>;
  /**
   * The native save dialog for a Rekordbox export, starting in the folder the
   * last export went to. `currentPath` reopens it where a previous choice was.
   */
  chooseRekordboxExportDestination?: (request?: {
    currentPath?: string | null;
  }) => Promise<RekordboxExportDestinationChoice>;
  // Discover (DISCOVER-09). Every answer is a DiscoverAnswer: a refusal a
  // person can act on arrives as a value with its code and Beatport class.
  /** What a new run starts from; whether a token is set and Beatport took it. */
  getDiscoverOptions?: () => Promise<DiscoverAnswer<DiscoverOptions>>;
  listDiscoveryRuns?: (params?: {
    limit?: number;
    offset?: number;
  }) => Promise<DiscoverAnswer<DiscoverRunList>>;
  getDiscoveryRun?: (params: { run_id: number }) => Promise<DiscoverAnswer<DiscoverRunHeader>>;
  getDiscoveryRunTracks?: (params: {
    run_id: number;
    owned?: DiscoverOwnedFilter;
    sort?: DiscoverRunSort;
    dir?: DiscoverSortDirection;
    offset?: number;
    limit?: number;
  }) => Promise<DiscoverAnswer<DiscoverRunTracksPage>>;
  /** A dig's results as rows of cards; `grouped` is false for a dig made before cards. */
  getDiscoveryRunGroups?: (params: { run_id: number }) => Promise<DiscoverAnswer<DiscoverRunGroups>>;
  /** A window of the merged tracks of one or more cards. */
  getDiscoveryGroupTracks?: (params: {
    run_id: number;
    groups: DiscoverGroupRef[];
    owned?: DiscoverOwnedFilter;
    sort?: DiscoverRunSort;
    dir?: DiscoverSortDirection;
    offset?: number;
    limit?: number;
  }) => Promise<DiscoverAnswer<DiscoverRunTracksPage>>;
  /** What ticking some cards would add: distinct tracks, and how many the library owns. */
  getDiscoveryGroupSummary?: (params: {
    run_id: number;
    groups: DiscoverGroupRef[];
  }) => Promise<DiscoverAnswer<DiscoverGroupSummary>>;
  /** A card's picture as an object URL, or null; release with `releaseTrackArtwork`. */
  getDiscoveryGroupArt?: (params: {
    run_id: number;
    kind: DiscoverGroupKind | "track";
    key: string;
    size?: ArtworkSize;
  }) => Promise<string | null>;
  /** A cached Beatport track's release cover as an object URL, or null; release with `releaseTrackArtwork`. */
  getDiscoveryTrackArt?: (params: { track_id: number; size?: ArtworkSize }) => Promise<string | null>;
  /** An artist's or label's picture as an object URL, or null (DEC-318); release with `releaseTrackArtwork`. */
  getDiscoveryEntityArt?: (params: { kind: EntityKind; beatport_id: number; size?: ArtworkSize }) => Promise<string | null>;
  /** The user's own Beatport playlists, to add tracks to one. */
  getBeatportPlaylists?: () => Promise<DiscoverAnswer<BeatportPlaylists>>;
  /** Start a discovery run; a refusal is an answer, and nothing starts. */
  startDiscoveryRun?: (
    params?: DiscoverRunRequest,
  ) => Promise<DiscoverAnswer<DiscoverJobStarted>>;
  /** Pick a stopped run up where it stopped; the same run, followed as a job. */
  continueDiscoveryRun?: (params: {
    run_id: number;
  }) => Promise<DiscoverAnswer<DiscoverJobStarted>>;
  deleteDiscoveryRun?: (params: {
    run_id: number;
  }) => Promise<DiscoverAnswer<DiscoverRunDeleted>>;
  getWantlist?: (params?: {
    owned?: DiscoverOwnedFilter;
    bought?: DiscoverOwnedFilter;
    sort?: WantlistSort;
    dir?: DiscoverSortDirection;
    offset?: number;
    limit?: number;
  }) => Promise<DiscoverAnswer<WantlistPage>>;
  addToWantlist?: (params: {
    track_ids?: number[];
    run_id?: number | null;
    /** Ticked cards of a dig (with `run_id`): their tracks the library does not own. */
    groups?: DiscoverGroupRef[];
  }) => Promise<DiscoverAnswer<WantlistChange>>;
  removeFromWantlist?: (params: {
    track_ids: number[];
  }) => Promise<DiscoverAnswer<WantlistChange>>;
  /** Set a note; null or blank text clears it. */
  setWantlistNote?: (params: {
    track_id: number;
    note: string | null;
  }) => Promise<DiscoverAnswer<WantlistChange>>;
  setWantlistBought?: (params: {
    track_ids: number[];
    bought: boolean;
  }) => Promise<DiscoverAnswer<WantlistChange>>;
  /** Push to a new Beatport playlist, by ids or by a run's table. */
  startBeatportPlaylistPush?: (
    params: BeatportPlaylistRequest,
  ) => Promise<DiscoverAnswer<DiscoverJobStarted>>;
  /** Saved artist and label lists for a dig, with their members. */
  getDiscoverLists?: (params?: {
    kind?: DiscoverListKind;
  }) => Promise<DiscoverAnswer<DiscoverLists>>;
  createDiscoverList?: (params: {
    kind: DiscoverListKind;
    name: string;
    members: string[];
  }) => Promise<DiscoverAnswer<DiscoverList>>;
  /** Rename and/or replace the members; what is left out is kept. */
  updateDiscoverList?: (params: {
    list_id: number;
    name?: string;
    members?: string[];
  }) => Promise<DiscoverAnswer<DiscoverList>>;
  deleteDiscoverList?: (params: {
    list_id: number;
  }) => Promise<DiscoverAnswer<DiscoverListDeleted>>;
  /** Resolve the library's accepted matches on Beatport, only when asked. */
  startBeatportResolve?: () => Promise<DiscoverAnswer<DiscoverJobStarted>>;
  /** Followed artists and labels with their new-track counts; the cache only. */
  getFollows?: (params?: { since?: string; until?: string }) => Promise<DiscoverAnswer<FollowsList>>;
  /** Beatport artists and labels by name, to follow: one Beatport request. */
  searchFollows?: (params: { q: string; limit?: number }) => Promise<DiscoverAnswer<FollowSearch>>;
  getFollowSuggestions?: (params?: {
    limit?: number;
  }) => Promise<DiscoverAnswer<FollowSuggestions>>;
  getFollowFeed?: (params?: {
    kind?: EntityKind;
    beatport_id?: number;
    owned?: DiscoverOwnedFilter;
    offset?: number;
    limit?: number;
    since?: string;
    until?: string;
  }) => Promise<DiscoverAnswer<FollowFeed>>;
  addFollow?: (params: {
    kind: EntityKind;
    beatport_id: number;
    name: string;
  }) => Promise<DiscoverAnswer<FollowChange>>;
  removeFollow?: (params: {
    kind: EntityKind;
    beatport_id: number;
  }) => Promise<DiscoverAnswer<FollowChange>>;
  markFollowsSeen?: (params?: {
    kind?: EntityKind;
    beatport_id?: number;
  }) => Promise<DiscoverAnswer<FollowSeenChange>>;
  /** Read each follow's releases from Beatport, as a job. */
  startFollowsCheck?: (params?: {
    refresh?: boolean;
  }) => Promise<DiscoverAnswer<DiscoverJobStarted>>;
  getEntityPage?: (params: {
    kind: EntityKind;
    ref: string;
  }) => Promise<DiscoverAnswer<EntityPage>>;
  getEntityBeatport?: (params: {
    kind: EntityKind;
    ref: string;
    refresh?: boolean;
    owned?: DiscoverOwnedFilter;
    offset?: number;
    limit?: number;
  }) => Promise<DiscoverAnswer<EntityBeatportHalf>>;
  /** A seed's suggestions; read their rows through getLibraryTrack. */
  getSimilarTracks?: (params: SimilarTracksRequest) => Promise<DiscoverAnswer<SimilarTracks>>;
  startLibraryImport?: (params: {
    xml_path: string;
  }) => Promise<LibraryImportStarted>;
  startLibraryRefreshPreview?: (params?: {
    xml_path?: string;
    /** Read the export even when its recorded state says it cannot have changed. */
    force?: boolean;
  }) => Promise<LibraryRefreshStarted>;
  startLibraryRefreshApply?: (params: {
    diff_id: string;
    confirm_references?: boolean;
  }) => Promise<LibraryRefreshStarted>;
  getLibrarySummary?: () => Promise<LibrarySummary>;
  exportSupportBundle?: (options?: {
    include_logs?: boolean;
    include_config?: boolean;
    sanitize?: boolean;
  }) => Promise<SupportBundleExportResult>;
  showItemInFolder?: (filePath: string) => Promise<void>;
  /**
   * Show the file a "Find in a folder" job located for one track (DEC-073). The page names the
   * find job and the track, never a path: the shell reads the path from that job's result.
   * Answers false when the job holds no file for that track.
   */
  showFoundFile?: (jobId: string, trackId: number) => Promise<boolean>;
  /**
   * Open a Beatport page in the system browser (DISCOVER-10). Only an https
   * page on beatport.com opens; anything else answers false, unopened.
   */
  openBeatportPage?: (url: string) => Promise<boolean>;
  getLogsDir?: () => Promise<LogsDirResponse>;
  getCuepointLog?: (options?: {
    level?: string;
    search?: string;
    tailLines?: number;
    maxBytes?: number;
    sanitize?: boolean;
  }) => Promise<CuepointLogResponse>;
  clearCuepointLogs?: () => Promise<ClearOkResponse>;
  clearCuepointCache?: () => Promise<ClearOkResponse>;
  setPrivacyExitPrefs?: (prefs: PrivacyExitPrefs) => Promise<{ ok: boolean }>;
  /** Which build this is (REPORT-07): shown in About. Absent from an older main. */
  buildInfo?: () => Promise<AppBuildInfo>;
  /** The updater (DIST-06). Absent in a browser tab, or in an older shell. */
  updates?: UpdatesBridge;
  /** Backups and restore (HARDEN-01b). Absent in a browser tab, or in an older shell. */
  backups?: BackupsBridge;
  /** The library's state at start and the way back from it (HARDEN-03). Absent in a browser tab, or in an older shell. */
  library?: LibraryBridge;
  /** After a stopped window was reloaded (HARDEN-05). Absent in a browser tab, or in an older shell. */
  windowRecovery?: WindowRecoveryBridge;
  /** How long a page took to draw, by destination id, for main's log. Absent in a browser tab. */
  reportPageSwitch?: (page: string, drawMs: number) => void;
  errorReporting?: {
    get: () => Promise<ErrorReportingState>;
    set: (enabled: boolean) => Promise<ErrorReportingState>;
  };
  /**
   * The one menu bar, which main builds (FLW-20, DEC-204). The renderer tells main the sizes and
   * the current one whenever the size changes, and main sends back the id of each command the
   * user picks, which `api/menuCommands.ts` lists. Absent in a browser tab and from an older main.
   */
  menu?: {
    setSizeState: (state: MenuSizeState) => Promise<void>;
    /** Which panels are open, for the check marks beside Track details and Sidebar (M497). */
    setViewState?: (state: { inspector: boolean; sidebar: boolean }) => Promise<void>;
    /** Listen for the menu's commands; returns the function that stops listening. */
    onCommand: (listener: (id: string) => void) => () => void;
  };
  /**
   * The app theme's colours for the frame around the page (M492, M495, M496): the page's
   * `--bg-app` as `#rrggbb` and its `color-scheme`. Main sets the window's background and the
   * system theme the title bar and native menu follow, and remembers both for the next launch.
   * Answers whether main took it.
   */
  setWindowTheme?: (theme: WindowThemeChoice) => Promise<boolean>;
  /**
   * The window's own full screen, for the Party view on macOS (the page's full screen strands the
   * page when left during the system's animation). `set` answers whether main took it; a leave
   * during the animation in waits for it to end. `onChanged` hears each change; returns the stop.
   */
  windowFullScreen?: {
    set: (on: boolean) => Promise<boolean>;
    onChanged: (listener: (on: boolean) => void) => () => void;
  };
  /** End-to-end runs only: `enabled()` answers true, and the page may be made to throw (REPORT-06). */
  testHooks?: {
    enabled: () => Promise<boolean>;
  };
  subscribeJobEvents: (
    jobId: string,
    onEvent: (event: JobStatus) => void,
  ) => () => void;
  /** The computer's locale for dates (`en-GB`), or null; `format/dates.ts` falls back to en-US (M498). */
  getSystemLocale?: () => string | null;
  openXmlFileDialog: () => Promise<OpenXmlDialogResult>;
  /** Save the Log viewer's text through the native dialog (M264, WO-8). */
  saveLogTextDialog?: (request: LogTextSaveRequest) => Promise<LogTextSaveResult>;
  resolveDroppedFilePath?: (file: File) => string | null;
  saveExportFileDialog: (options: {
    defaultPath?: string;
    format: ExportFormat;
  }) => Promise<SaveExportDialogResult>;
}

declare global {
  interface Window {
    cuepoint?: CuePointBridge;
  }
}

/**
 * True inside the desktop app. Asked of `getJob`, which every build of the
 * bridge has; it used to be asked of the file-based match job, which retired
 * with inKey (DEC-071).
 */
export function hasEngineBridge(): boolean {
  return typeof window.cuepoint?.getJob === "function";
}
